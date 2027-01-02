from logstats import count_levels

lines = ["2027-01-05 ERROR disk full: /dev/sda1", "", "2027-01-05 info started", "2027-01-06 INFO stopped", "   "]
assert count_levels(lines) == {"ERROR": 1, "INFO": 2}
assert count_levels(["2027-01-05 WARN hot"]) == {"WARN": 1}, "counts leak from one call to the next"
