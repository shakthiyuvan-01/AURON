"""Turn a log file into counts per level."""


def count_levels(lines, counts=None):
    """How many lines there are of each level. A line looks like
    "2027-01-05 ERROR disk full: /dev/sda1". Levels are counted in capitals,
    and blank lines are skipped."""
    counts = {} if counts is None else counts
    for line in lines:
        if not line.strip():
            continue
        level = line.split()[1].upper()
        counts[level] = counts.get(level, 0) + 1
    return counts
