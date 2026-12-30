import java.io.*;
import java.sql.*;
import java.util.*;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import org.apache.calcite.jdbc.CalciteConnection;
import org.apache.calcite.schema.*;
import org.apache.calcite.schema.impl.AbstractTable;
import org.apache.calcite.rel.type.*;
import org.apache.calcite.sql.type.SqlTypeName;
import org.apache.calcite.linq4j.*;
import org.apache.calcite.DataContext;

public class CalciteSourceProbe {
  static final ObjectMapper G = new ObjectMapper();
  static Iterable<Map.Entry<String,JsonNode>> fields(JsonNode node) { return () -> node.fields(); }
  static class MemoryTable extends AbstractTable implements ScannableTable {
    final JsonNode columns;
    List<Object[]> rows = new ArrayList<>();
    MemoryTable(JsonNode columns) { this.columns = columns; }
    public RelDataType getRowType(RelDataTypeFactory factory) {
      RelDataTypeFactory.Builder b = factory.builder();
      for (Map.Entry<String,JsonNode> e : fields(columns)) {
        JsonNode spec = e.getValue();
        String type = spec.get("type").asText().toUpperCase(Locale.ROOT);
        RelDataType rt;
        if (type.startsWith("VARCHAR")) {
          int width = type.contains("(") ? Integer.parseInt(type.substring(type.indexOf('(')+1,type.indexOf(')'))) : 64;
          rt = factory.createSqlType(SqlTypeName.VARCHAR,width);
        } else if (type.startsWith("DECIMAL")) {
          String[] dims=type.substring(type.indexOf('(')+1,type.indexOf(')')).split(",");
          rt=factory.createSqlType(SqlTypeName.DECIMAL,Integer.parseInt(dims[0]),Integer.parseInt(dims[1]));
        }
        else if (type.equals("TIMESTAMP")) rt = factory.createSqlType(SqlTypeName.TIMESTAMP,0);
        else if (type.equals("SMALLINT")) rt = factory.createSqlType(SqlTypeName.SMALLINT);
        else if (type.equals("TINYINT")) rt = factory.createSqlType(SqlTypeName.TINYINT);
        else if (type.equals("DATE")) rt = factory.createSqlType(SqlTypeName.DATE);
        else if (type.equals("BOOLEAN")) rt = factory.createSqlType(SqlTypeName.BOOLEAN);
        else if (type.equals("BIGINT")) rt = factory.createSqlType(SqlTypeName.BIGINT);
        else rt = factory.createSqlType(SqlTypeName.INTEGER);
        b.add(e.getKey(), factory.createTypeWithNullability(rt,spec.get("nullable").asBoolean()));
      }
      return b.build();
    }
    void load(ArrayNode input) {
      List<Object[]> replacement = new ArrayList<>();
      for (JsonNode element : input) {
        JsonNode row = element;
        Object[] values = new Object[columns.size()]; int i=0;
        for (Map.Entry<String,JsonNode> e : fields(columns)) {
          JsonNode v = row.get(e.getKey()); String type = e.getValue().get("type").asText().toUpperCase(Locale.ROOT);
          if (v == null || v.isNull()) values[i++] = null;
          else if (type.startsWith("VARCHAR")) values[i++] = v.asText();
          else if (type.equals("BOOLEAN")) values[i++] = v.asBoolean();
          else if (type.equals("DATE")) values[i++] = (int)java.time.LocalDate.parse(v.asText()).toEpochDay();
          else if (type.equals("TIMESTAMP")) values[i++] = java.time.LocalDateTime.parse(v.asText().replace(' ','T')).toInstant(java.time.ZoneOffset.UTC).toEpochMilli();
          else if (type.startsWith("DECIMAL")) values[i++] = new java.math.BigDecimal(v.asText());
          else if (type.equals("SMALLINT")) values[i++] = (short)v.asInt();
          else if (type.equals("TINYINT")) values[i++] = (byte)v.asInt();
          else if (type.equals("BIGINT")) values[i++] = v.asLong();
          else values[i++] = v.asInt();
        }
        replacement.add(values);
      }
      rows = replacement;
    }
    public Enumerable<Object[]> scan(DataContext context) { return Linq4j.asEnumerable(rows); }
  }
  public static void main(String[] args) throws Exception {
    Class.forName("org.apache.calcite.jdbc.Driver");
    BufferedReader reader = new BufferedReader(new InputStreamReader(System.in));
    PrintWriter writer = new PrintWriter(new OutputStreamWriter(System.out),true);
    Connection conn = null; List<PreparedStatement> prepared = new ArrayList<>();
    Map<String,MemoryTable> tables = new LinkedHashMap<>();
    String line;
    while ((line=reader.readLine()) != null) {
      ObjectNode out = G.createObjectNode();
      try {
        JsonNode request = G.readTree(line);
        String op = request.get("op").asText();
        if (op.equals("init")) {
          for (PreparedStatement p : prepared) if (p != null) p.close(); prepared.clear();
          if (conn != null) conn.close();
          Properties props = new Properties();
          props.setProperty("caseSensitive","true");
          props.setProperty("timeZone","UTC");
          conn = DriverManager.getConnection("jdbc:calcite:",props);
          SchemaPlus root = conn.unwrap(CalciteConnection.class).getRootSchema(); tables.clear();
          JsonNode schemas = request.get("tables");
          for (Map.Entry<String,JsonNode> e : fields(schemas)) {
            MemoryTable table = new MemoryTable(e.getValue().get("columns"));
            tables.put(e.getKey(),table); root.add(e.getKey(),table);
          }
          ArrayNode checks = G.createArrayNode();
          for (JsonNode sql : request.get("sql")) {
            ObjectNode item = G.createObjectNode();
            try { prepared.add(conn.prepareStatement(sql.asText())); item.put("status","OK"); }
            catch (Throwable exc) { prepared.add(null); item.put("status","ERROR"); item.put("error",exc.toString()); }
            checks.add(item);
          }
          out.put("status","READY"); out.set("queries",checks);
          out.put("version",conn.getMetaData().getDatabaseProductVersion());
        } else if (op.equals("execute")) {
          JsonNode instance = request.get("instance");
          for (Map.Entry<String,MemoryTable> e : tables.entrySet()) e.getValue().load((ArrayNode)instance.get(e.getKey()));
          ArrayNode results = G.createArrayNode();
          for (PreparedStatement statement : prepared) {
            ObjectNode item = G.createObjectNode();
            if (statement == null) { item.put("status","PREPARE_ERROR"); results.add(item); continue; }
            try (ResultSet rs=statement.executeQuery()) {
              ArrayNode types = G.createArrayNode(), values = G.createArrayNode();
              ResultSetMetaData md=rs.getMetaData();
              for (int i=1;i<=md.getColumnCount();i++) types.add(md.getColumnType(i));
              while (rs.next()) {
                ArrayNode row = G.createArrayNode();
                for (int i=1;i<=md.getColumnCount();i++) {
                  String v = rs.getString(i); row.add(v == null ? NullNode.instance : TextNode.valueOf(v));
                }
                values.add(row);
              }
              item.put("status","OK"); item.set("types",types); item.set("rows",values);
            } catch (Throwable exc) { item.put("status","ERROR"); item.put("error",exc.toString()); }
            results.add(item);
          }
          out.put("status","OK"); out.set("queries",results);
        } else throw new IllegalArgumentException("Unknown operation");
      } catch (Throwable exc) { out.put("status","ERROR"); out.put("error",exc.toString()); }
      writer.println(G.writeValueAsString(out));
    }
    if (conn != null) conn.close();
  }
}
