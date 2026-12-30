import java.io.OutputStream;
import java.io.PrintStream;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import sqlsolver.api.entry.Verification;
import sqlsolver.superopt.logic.LogicSupport;
import sqlsolver.superopt.logic.VerificationResult;

public final class Solve {
    public static void main(String[] args) throws Exception {
        LogicSupport.dumpLiaFormulas = true;
        ExecutorService worker = Executors.newSingleThreadExecutor();
        PrintStream diagnostics = System.err;
        try (PrintWriter out = new PrintWriter(Files.newBufferedWriter(
                Path.of(args[1]), StandardCharsets.UTF_8, StandardOpenOption.CREATE, StandardOpenOption.APPEND))) {
            PrintStream sink = new PrintStream(OutputStream.nullOutputStream());
            System.setOut(sink);
            System.setErr(sink);
            for (String line : Files.readAllLines(Path.of(args[0]))) {
                String[] row = line.split("\t", -1);
                Future<VerificationResult> answer = worker.submit(() -> Verification.verify(
                        Probe.decode(row[1]), Probe.decode(row[2]), Probe.decode(row[3])));
                String verdict;
                try {
                    verdict = answer.get(20, TimeUnit.SECONDS).toString();
                } catch (TimeoutException timeout) {
                    answer.cancel(true);
                    verdict = "TIMEOUT";
                } catch (Throwable error) {
                    diagnostics.println(row[0] + " " + error);
                    verdict = "ERROR";
                }
                out.println(row[0] + "\t" + verdict);
                out.flush();
                if ("TIMEOUT".equals(verdict)) {
                    System.exit(124);
                }
            }
        } finally {
            worker.shutdownNow();
        }
    }
}
