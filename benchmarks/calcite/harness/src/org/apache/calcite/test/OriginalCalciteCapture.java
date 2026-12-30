package org.apache.calcite.test;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.calcite.plan.RelOptUtil;
import org.apache.calcite.rel.RelNode;
import org.apache.calcite.rel.RelVisitor;
import org.apache.calcite.rel.core.TableScan;
import org.apache.calcite.rel.rel2sql.RelToSqlConverter;
import org.apache.calcite.rel.type.RelDataTypeField;
import org.apache.calcite.sql.SqlDialect;
import org.apache.calcite.sql.SqlIdentifier;
import org.apache.calcite.sql.SqlNode;
import org.apache.calcite.sql.dialect.CalciteSqlDialect;
import org.apache.calcite.sql.dialect.MysqlSqlDialect;
import org.apache.calcite.sql.util.SqlShuttle;
import org.apache.calcite.util.ImmutableBitSet;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Disabled;
import java.lang.reflect.Method;
import java.nio.file.*;
import java.util.*;

public class OriginalCalciteCapture {
  static String current;
  static Map<String,Object> pending;
  static final List<Map<String,Object>> events = new ArrayList<>();
  static final ObjectMapper JSON = new ObjectMapper();

  static Map<String,Object> describe(RelNode rel) {
    Map<String,Object> result = new LinkedHashMap<>();
    result.put("plan", RelOptUtil.toString(rel));
    Map<String,Object> tables = new LinkedHashMap<>();
    Map<List<String>,String> mapping = new LinkedHashMap<>();
    new RelVisitor() {
      public void visit(RelNode node, int ordinal, RelNode parent) {
        if (node instanceof TableScan) {
          TableScan scan = (TableScan) node;
          List<String> path = scan.getTable().getQualifiedName();
          String name = path.get(path.size()-1);
          if (mapping.containsValue(name) && !mapping.containsKey(path))
            throw new IllegalArgumentException("Colliding physical table names: " + path);
          mapping.put(path, name);
          Map<String,Object> table = new LinkedHashMap<>();
          table.put("qualified_name", path);
          Map<String,Object> columns = new LinkedHashMap<>();
          for (RelDataTypeField f : scan.getRowType().getFieldList()) {
            Map<String,Object> spec = new LinkedHashMap<>();
            spec.put("type", f.getType().getSqlTypeName().name());
            spec.put("precision", f.getType().getPrecision());
            spec.put("scale", f.getType().getScale());
            spec.put("nullable", f.getType().isNullable());
            spec.put("full_type", f.getType().getFullTypeString());
            columns.put(f.getName(), spec);
          }
          table.put("columns", columns);
          List<List<String>> keys = new ArrayList<>();
          List<ImmutableBitSet> bits = scan.getTable().getKeys();
          if (bits != null) for (ImmutableBitSet key : bits) {
            List<String> names = new ArrayList<>();
            for (int i : key) names.add(scan.getRowType().getFieldList().get(i).getName());
            keys.add(names);
          }
          table.put("keys", keys);
          table.put("referential_constraints", String.valueOf(scan.getTable().getReferentialConstraints()));
          Object previous = tables.put(name,table);
          if (previous != null && !previous.equals(table))
            throw new IllegalArgumentException("Different schemas for " + name);
        }
        super.visit(node, ordinal, parent);
      }
    }.go(rel);
    result.put("tables", tables);
    Map<String,Object> sql = new LinkedHashMap<>();
    for (Map.Entry<String,SqlDialect> d : new LinkedHashMap<String,SqlDialect>() {{
      put("calcite", CalciteSqlDialect.DEFAULT); put("mysql", MysqlSqlDialect.DEFAULT);
    }}.entrySet()) {
      Map<String,Object> rendering = new LinkedHashMap<>();
      try {
        SqlNode raw = new RelToSqlConverter(d.getValue()).visitRoot(rel).asStatement();
        rendering.put("qualified_sql", raw.toSqlString(d.getValue()).getSql());
        SqlNode normalized = raw.accept(new SqlShuttle() {
          public SqlNode visit(SqlIdentifier id) {
            String name = mapping.get(id.names);
            return name == null ? id : new SqlIdentifier(name, id.getParserPosition());
          }
        });
        rendering.put("sql", normalized.toSqlString(d.getValue()).getSql());
        rendering.put("status", "OK");
      } catch (Throwable e) {
        rendering.put("status", "EXPORT_ERROR"); rendering.put("error",e.toString());
      }
      sql.put(d.getKey(),rendering);
    }
    result.put("renderings",sql);
    return result;
  }

  static RelNode before(RelOptFixture fixture, RelNode rel) {
    pending = new LinkedHashMap<>();
    pending.put("test_method",current);
    pending.put("event_index",events.size()+1);
    pending.put("source_supplier",fixture.relSupplier instanceof RelSupplier.SqlRelSupplier
        ? fixture.relSupplier.toString() : "RelBuilder function; see original test method");
    try { pending.put("before",describe(rel)); }
    catch (Throwable e) { pending.put("before_error",e.toString()); }
    events.add(pending);
    return rel;
  }

  static RelNode after(RelOptFixture fixture, RelNode rel) {
    if (pending == null) throw new IllegalStateException("Missing observation before optimizer");
    try { pending.put("after",describe(rel)); }
    catch (Throwable e) { pending.put("after_error",e.toString()); }
    pending=null;
    return rel;
  }

  public static void main(String[] args) throws Exception {
    Path out=Paths.get(args[0]); Files.createDirectories(out);
    Method[] all=RelOptRulesTest.class.getDeclaredMethods();
    Arrays.sort(all,Comparator.comparing(Method::getName));
    List<Map<String,Object>> tests=new ArrayList<>();
    for (Method m:all) {
      if (!m.isAnnotationPresent(Test.class)) continue;
      current=m.getName(); pending=null;
      Map<String,Object> test=new LinkedHashMap<>(); test.put("test_method",current);
      int first=events.size(); long start=System.nanoTime();
      if (m.isAnnotationPresent(Disabled.class)) {
        test.put("status","DISABLED_BY_UPSTREAM"); test.put("reason",m.getAnnotation(Disabled.class).value());
      } else {
        try { m.setAccessible(true); m.invoke(new RelOptRulesTest()); test.put("status","PASS"); }
        catch(Throwable e) {
          Throwable cause=e.getCause()==null?e:e.getCause();
          test.put("status","TEST_FAILURE"); test.put("error",cause.toString());
        }
      }
      for(int i=first;i<events.size();i++) events.get(i).put("upstream_test_status",test.get("status"));
      test.put("observed_pairs",events.size()-first);
      test.put("elapsed_sec",(System.nanoTime()-start)/1e9); tests.add(test);
      Files.write(out.resolve("test_inventory.json"), JSON.writerWithDefaultPrettyPrinter().writeValueAsBytes(tests));
      try(java.io.BufferedWriter writer=Files.newBufferedWriter(out.resolve("observed_pairs.jsonl"))) {
        for(Map<String,Object> event:events) {writer.write(JSON.writeValueAsString(event));writer.newLine();}
      }
      if (tests.size()%50==0) System.out.println("TESTS="+tests.size()+" OBSERVATIONS="+events.size()+" LAST="+current);
    }
    System.out.println("COMPLETE TESTS="+tests.size()+" OBSERVATIONS="+events.size());
  }
}
