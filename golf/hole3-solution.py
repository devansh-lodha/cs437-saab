def line_stats(p): return (sum(1 for _ in open(p)), sum(len(l.split()) for l in open(p)), max((len(l) for l in open(p)), default=0))
