#!/usr/bin/env ruby
# sf-process-governor — Ruby port conformance check.
W = { error: 0.30, retry: 0.15, fail: 0.20, oom: 0.50, timeout: 0.45,
      poll_minute: 0.04, resource_over: 0.40, stall_minute: 0.03 }

def tok(s)
  s = "na" if s.nil? || s.empty?
  s = s.gsub(/[^A-Za-z0-9_]+/, "-").gsub(/\A-+|-+\z/, "")
  s.empty? ? "na" : s
end

def subject(p, k, e, pk, a)
  [p, tok(k), tok(e), tok(pk), tok(a)].join(".")
end

def padd(s)
  W[:error]*s[0] + W[:retry]*s[1] + W[:fail]*s[2] + W[:oom]*s[3] +
    W[:timeout]*s[4] + W[:poll_minute]*(s[5]/60.0) +
    W[:resource_over]*[0.0, s[6]-1.0].max + W[:stall_minute]*(s[7]/60.0)
end

path = File.join(__dir__, "..", "conformance", "vectors.tsv")
pass = 0; fail = 0
File.read(path).each_line do |line|
  line = line.chomp
  next if line.empty? || line.start_with?("#")
  f = line.split("\t", -1)
  case f[0]
  when "SUBJECT"
    got = subject(f[1], f[2], f[3], f[4], f[5])
    if got == f[7] then pass += 1 else fail += 1; warn "SUBJECT FAIL want=#{f[7]} got=#{got}" end
  when "PRESSURE"
    sig = f[1, 8].map(&:to_f)
    add = padd(sig); p = [1.0, add].min
    want_add = f[10].to_f; want_p = f[11].to_f
    if (add - want_add).abs < 1e-6 && (p - want_p).abs < 1e-6 then pass += 1
    else fail += 1; warn "PRESSURE FAIL want=#{want_add}/#{want_p} got=#{add}/#{p}" end
  end
end
puts "ruby: #{pass} passed, #{fail} failed"
exit(fail > 0 ? 1 : 0)
