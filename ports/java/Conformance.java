// sf-process-governor — Java port conformance check.
import java.nio.file.*;
import java.util.*;

public class Conformance {
    static double[] mk() { return new double[]{0.30,0.15,0.20,0.50,0.45,0.04,0.40,0.03}; }
    // order: error retry fail oom timeout poll_minute resource_over stall_minute

    static String tok(String s) {
        if (s == null || s.isEmpty()) s = "na";
        s = s.replaceAll("[^A-Za-z0-9_]+", "-").replaceAll("^-+|-+$", "");
        return s.isEmpty() ? "na" : s;
    }
    static String subject(String p, String k, String e, String pk, String a) {
        return String.join(".", p, tok(k), tok(e), tok(pk), tok(a));
    }
    static double pressureAdd(double[] s) {
        double[] w = mk();
        return w[0]*s[0] + w[1]*s[1] + w[2]*s[2] + w[3]*s[3] + w[4]*s[4]
             + w[5]*(s[5]/60.0) + w[6]*Math.max(0.0, s[6]-1.0) + w[7]*(s[7]/60.0);
    }

    public static void main(String[] args) throws Exception {
        Path path = Paths.get(System.getProperty("user.dir"), "..", "conformance", "vectors.tsv");
        int pass = 0, fail = 0;
        for (String line : Files.readAllLines(path)) {
            if (line.isEmpty() || line.startsWith("#")) continue;
            String[] f = line.split("\t", -1);
            if (f[0].equals("SUBJECT")) {
                String got = subject(f[1], f[2], f[3], f[4], f[5]);
                if (got.equals(f[7])) pass++;
                else { fail++; System.out.println("SUBJECT FAIL want=" + f[7] + " got=" + got); }
            } else if (f[0].equals("PRESSURE")) {
                double[] sig = new double[8];
                for (int i = 0; i < 8; i++) sig[i] = Double.parseDouble(f[1+i]);
                double add = pressureAdd(sig), p = Math.min(1.0, add);
                double wantAdd = Double.parseDouble(f[10]), wantP = Double.parseDouble(f[11]);
                if (Math.abs(add-wantAdd) < 1e-6 && Math.abs(p-wantP) < 1e-6) pass++;
                else { fail++; System.out.println("PRESSURE FAIL want=" + wantAdd + "/" + wantP + " got=" + add + "/" + p); }
            }
        }
        System.out.println("java: " + pass + " passed, " + fail + " failed");
        System.exit(fail > 0 ? 1 : 0);
    }
}
