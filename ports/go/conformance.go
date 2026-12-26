// sf-process-governor — Go port conformance check.
package main

import (
	"bufio"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

var w = map[string]float64{
	"error": 0.30, "retry": 0.15, "fail": 0.20, "oom": 0.50, "timeout": 0.45,
	"poll_minute": 0.04, "resource_over": 0.40, "stall_minute": 0.03,
}

var re = regexp.MustCompile(`[^A-Za-z0-9_]+`)

func tok(s string) string {
	if s == "" {
		s = "na"
	}
	s = re.ReplaceAllString(s, "-")
	s = strings.Trim(s, "-")
	if s == "" {
		return "na"
	}
	return s
}

func subject(prefix, kind, env, pack, agent string) string {
	return strings.Join([]string{prefix, tok(kind), tok(env), tok(pack), tok(agent)}, ".")
}

func pressureAdd(s []float64) float64 {
	return w["error"]*s[0] + w["retry"]*s[1] + w["fail"]*s[2] + w["oom"]*s[3] +
		w["timeout"]*s[4] + w["poll_minute"]*(s[5]/60.0) +
		w["resource_over"]*math.Max(0.0, s[6]-1.0) + w["stall_minute"]*(s[7]/60.0)
}

func main() {
	dir, _ := os.Getwd()
	path := filepath.Join(dir, "..", "conformance", "vectors.tsv")
	fh, err := os.Open(path)
	if err != nil {
		fmt.Println(err)
		os.Exit(2)
	}
	defer fh.Close()
	pass, fail := 0, 0
	sc := bufio.NewScanner(fh)
	for sc.Scan() {
		line := sc.Text()
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		f := strings.Split(line, "\t")
		switch f[0] {
		case "SUBJECT":
			got := subject(f[1], f[2], f[3], f[4], f[5])
			if got == f[7] {
				pass++
			} else {
				fail++
				fmt.Printf("SUBJECT FAIL want=%s got=%s\n", f[7], got)
			}
		case "PRESSURE":
			sig := make([]float64, 8)
			for i := 0; i < 8; i++ {
				sig[i], _ = strconv.ParseFloat(f[1+i], 64)
			}
			add := pressureAdd(sig)
			p := math.Min(1.0, add)
			wantAdd, _ := strconv.ParseFloat(f[10], 64)
			wantP, _ := strconv.ParseFloat(f[11], 64)
			if math.Abs(add-wantAdd) < 1e-6 && math.Abs(p-wantP) < 1e-6 {
				pass++
			} else {
				fail++
				fmt.Printf("PRESSURE FAIL want=%g/%g got=%g/%g\n", wantAdd, wantP, add, p)
			}
		}
	}
	fmt.Printf("go: %d passed, %d failed\n", pass, fail)
	if fail > 0 {
		os.Exit(1)
	}
}
