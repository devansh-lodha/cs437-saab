top_word = lambda text: max(((text.lower().split()).count(w), - (text.lower().split()).index(w), w) for w in set(text.lower().split()))[2]
