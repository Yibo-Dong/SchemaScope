import java.io.PrintWriter;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import sqlsolver.api.query.QueryPair;
import sqlsolver.sql.calcite.CalciteSupport;
import sqlsolver.sql.schema.Schema;

public final class Probe {
    static String decode(String field) {
        return new String(Base64.getDecoder().decode(field), StandardCharsets.UTF_8);
    }

    private static QueryPair parse(Method read, String[] row, Schema schema) throws Exception {
        List<String> inputs = Arrays.asList(decode(row[1]), decode(row[2]));
        List<?> pairs = (List<?>) read.invoke(null, inputs, schema);
        return (QueryPair) pairs.get(0);
    }

    public static void main(String[] args) throws Exception {
        Method read = Class.forName("sqlsolver.api.entry.VerificationImpl")
                           .getDeclaredMethod("readPairs", List.class, Schema.class);
        read.setAccessible(true);
        Map<String, Schema> schemas = new HashMap<>();
        try (PrintWriter out = new PrintWriter(args[1], StandardCharsets.UTF_8)) {
            for (String line : Files.readAllLines(Path.of(args[0]))) {
                String[] row = line.split("\t", -1);
                String status;
                try {
                    String ddl = decode(row[3]);
                    Schema schema = schemas.get(ddl);
                    if (schema == null) {
                        schema = CalciteSupport.getSchema(ddl);
                        schemas.put(ddl, schema);
                    }
                    QueryPair pair = parse(read, row, schema);
                    status = pair.getPlan0() != null && pair.getPlan1() != null
                            ? "ACCEPTED" : "FRONTEND_REJECTED";
                } catch (Throwable error) {
                    Throwable cause = error instanceof InvocationTargetException ? error.getCause() : error;
                    System.err.println(row[0] + " " + cause);
                    status = "FRONTEND_EXCEPTION";
                }
                out.println(row[0] + "\t" + status);
                out.flush();
            }
        }
    }
}
