"""python3 tests/test_search_retry.py: a silent news source, front pages, and the language of the headlines. A stand-in search server, no network."""
import asyncio, os, pathlib, sys
from aiohttp import web
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bot"))
os.environ["SEARXNG_URL"] = "http://127.0.0.1:8899/search"
from func.web_search import search
asked, silent, news_titles = [], 0, []
FRONT = [("MEO", "https://meo.pt/"), ("Notícias de Lisboa - SAPO", "https://sapo.pt/noticias/lisboa"), ("Lisboa: últimas notícias", "https://x.pt/local/lisboa"), ("Lisbon News | Example", "https://x.com/europe/lisbon-news")]
STORY = ("Lisboa fecha a Baixa aos carros", "https://x.pt/2027/01/01/lisboa-fecha-a-baixa-aos-carros")
fallback = []
async def answer(request):
    asked.append((request.query["categories"], request.query["language"]))
    news = request.query["categories"] == "news"
    found = ([] if len(asked) <= silent else [(t, "https://x") for t in news_titles]) if news else fallback
    return web.json_response({"results": [{"title": t, "url": u, "content": ""} for t, u in found]})
async def main():
    global silent, news_titles, fallback
    app = web.Application(); app.router.add_get("/search", answer); runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", 8899).start()
    async def ask(question, titles, general=FRONT + [STORY], quiet=0):
        global silent, news_titles, fallback
        asked.clear(); silent, news_titles, fallback = quiet, titles, general
        found, news = await search(question)
        return [r[0] for r in found], news
    PT, EN = ["Lisboa abre o ano", "Greve no metro de Lisboa"], ["Lisbon opens the year", "Metro strike in Lisbon", "Vasco da Gama bridge closes in Lisbon"]
    question = "Quais são as 2 notícias de hoje em Lisboa?"
    for quiet in (0, 4):
        found, news = await ask(question, PT, quiet=quiet)
        assert news and sorted(found) == sorted(PT) and asked[-1] == ("news", "pt-PT"), (quiet, asked, found)
    assert await ask(question, [], quiet=99) == ([STORY[0]], True), asked  # no front pages from the general search
    assert await ask(question, [], FRONT) == ([], True)
    # Asked in English about Portugal: searched and shown in Portuguese, without the Spanish ones
    spanish = "El Oporto ficha a un delantero"
    for q in ("top 3 news in Lisbon today", "Top 5 news in Portugal today"):
        found, news = await ask(q, PT + [spanish])
        assert news and sorted(found) == sorted(PT) and {l for _, l in asked} == {"pt-PT"}, (asked, found)
    # Other English questions stay English
    EN, PT = ["Madrid opens the year", "Metro strike in Madrid", "Toledo bridge closes in Madrid"], ["Madrid abre o ano", "Greve no metro de Madrid"]
    found, news = await ask("top 3 news in Madrid today", PT + EN + ["El metro de Madrid cierra"])
    assert news and sorted(found) == sorted(EN) and {l for _, l in asked} == {"en"}, (asked, found)
    # Only Portuguese headlines for an English question: not shown word for word, the model answers in English from them
    found, news = await ask("top 2 news in Madrid today", PT + ["El metro de Madrid cierra"], [])
    assert not news and sorted(found) == sorted(PT), (news, found)
    await runner.cleanup(); print("all good")
asyncio.run(main())
