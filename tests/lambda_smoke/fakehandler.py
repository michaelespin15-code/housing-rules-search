from housing_search import web
from housing_search.webeval import FakeModel, evaluation_resources

web.build_resources = lambda: evaluation_resources("fake")
web.OpenAIClient = lambda **options: FakeModel(web.resources().index.vectors.shape[1])
handler = web.handler
