<?php
// sf-process-governor — PHP port conformance check.
$W = ['error'=>0.30,'retry'=>0.15,'fail'=>0.20,'oom'=>0.50,'timeout'=>0.45,
      'poll_minute'=>0.04,'resource_over'=>0.40,'stall_minute'=>0.03];

function tok($s) {
    if ($s === null || $s === '') $s = 'na';
    $s = preg_replace('/[^A-Za-z0-9_]+/', '-', $s);
    $s = trim($s, '-');
    return $s === '' ? 'na' : $s;
}
function subj($p,$k,$e,$pk,$a) { return implode('.', [$p, tok($k), tok($e), tok($pk), tok($a)]); }
function padd($s) {
    global $W;
    return $W['error']*$s[0] + $W['retry']*$s[1] + $W['fail']*$s[2] + $W['oom']*$s[3]
         + $W['timeout']*$s[4] + $W['poll_minute']*($s[5]/60.0)
         + $W['resource_over']*max(0.0, $s[6]-1.0) + $W['stall_minute']*($s[7]/60.0);
}

$path = __DIR__ . '/../conformance/vectors.tsv';
$pass = 0; $fail = 0;
foreach (explode("\n", file_get_contents($path)) as $line) {
    if ($line === '' || $line[0] === '#') continue;
    $f = explode("\t", $line);
    if ($f[0] === 'SUBJECT') {
        $got = subj($f[1],$f[2],$f[3],$f[4],$f[5]);
        if ($got === $f[7]) $pass++; else { $fail++; echo "SUBJECT FAIL want={$f[7]} got=$got\n"; }
    } elseif ($f[0] === 'PRESSURE') {
        $sig = array_map('floatval', array_slice($f, 1, 8));
        $add = padd($sig); $p = min(1.0, $add);
        $wantAdd = floatval($f[10]); $wantP = floatval($f[11]);
        if (abs($add-$wantAdd) < 1e-6 && abs($p-$wantP) < 1e-6) $pass++;
        else { $fail++; echo "PRESSURE FAIL want=$wantAdd/$wantP got=$add/$p\n"; }
    }
}
echo "php: $pass passed, $fail failed\n";
exit($fail > 0 ? 1 : 0);
