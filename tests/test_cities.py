"""A city in the question must be named as a whole word, with or without accents."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot" / "func"))
import web_search as w
def titles(found, q): return [r[0] for r in w.best([(t, "u", "", "") for t in found], q, 10)]
porto = ["Portugal vence Espanha por 2-0", "Porta-aviões chega a Lisboa", "Portugueses poupam menos", "Obras no Porto fecham a ponte"]
assert titles(porto, "news Porto") == ["Obras no Porto fecham a ponte"], titles(porto, "news Porto")
braga = ["Bragantino perde no Brasil", "Bragança regista neve", "Braga abre mercado"]
assert titles(braga, "news Braga") == ["Braga abre mercado"], titles(braga, "news Braga")
assert titles(["Greve em Setúbal", "Farol de Lisboa"], "news Setubal") == ["Greve em Setúbal"]
assert titles(["Festa em Évora"], "noticias de Evora") == ["Festa em Évora"]
assert titles(["Festa em Évora"], "notícias de Évora") == ["Festa em Évora"]
assert titles(["Incêndio em Lisboa"], "news in Lisbon today") == ["Incêndio em Lisboa"]
print("cities: ok")

# /history shows what the user typed, not the search results put in front of it
asked = w.prepare([("Title", "u", "today", "text")]) + "What is the capital of Australia?"
assert w.typed(asked) == "What is the capital of Australia?", w.typed(asked)[:80]
assert w.typed("hello") == "hello"
print("history text: ok")
