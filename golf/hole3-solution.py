line_stats=lambda p: (lambda s: (len(s.splitlines()), len(s.split()), max(map(len, s.splitlines()), default=0)))(open(p).read())
