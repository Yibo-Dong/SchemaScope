import org.apache.calcite.sql.parser.impl.SqlParserImpl;
import org.apache.calcite.sql.parser.impl.SqlParserImplConstants;
import java.io.StringReader;
public class CalciteReservedWords {
  public static void main(String[] a) {
    SqlParserImpl p = new SqlParserImpl(new StringReader(""));
    java.util.TreeSet<String> out = new java.util.TreeSet<>();
    for (String t : SqlParserImplConstants.tokenImage) {
      if (t.startsWith("\"") && t.endsWith("\"") && t.length() > 2) {
        String w = t.substring(1, t.length() - 1);
        if (w.matches("[A-Z_][A-Z0-9_]*") && p.getMetadata().isReservedWord(w)) out.add(w);
      }
    }
    for (String w : out) System.out.println(w);
  }
}
