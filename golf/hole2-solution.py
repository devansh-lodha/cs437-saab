top_word=lambda t:max(w:=t.lower().split(),key=w.count)
