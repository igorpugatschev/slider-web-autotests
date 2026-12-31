"""Передать браузеру реальный ответ загрузки только после команды «Нет заливки»."""
from contextlib import contextmanager
from urllib.parse import urlsplit


@contextmanager
def hold_shape_upload(page, *, allow_replacement=False):
    endpoint = urlsplit(page.url)._replace(path="/library/add", query="", fragment="").geturl()
    cdp = page.context.new_cdp_session(page)
    held = []
    def intercept(event):
        rid = event['requestId']
        if event['request']['method'] != 'POST' or (held and allow_replacement):
            cdp.send('Fetch.continueRequest', {'requestId':rid})
            return
        assert not held, 'Неоднозначная загрузка'
        held.append(event)
    def release():
        import base64
        import json
        assert len(held)==1, 'Нет реального ответа для передачи браузеру'
        event=held[0]; rid=event['requestId']
        assert 200 <= event.get('responseStatusCode',0) < 300, ('upstream HTTP',event.get('responseStatusCode'))
        data=cdp.send('Fetch.getResponseBody',{'requestId':rid})
        body=json.loads(base64.b64decode(data['body']) if data['base64Encoded'] else data['body'])
        assert body.get('success') and body.get('src'), 'Сервер не принял файл'
        held.clear()  # При ошибке транспорта неизвестно, успел ли браузер доставить ответ.
        cdp.send('Fetch.continueRequest',{'requestId':rid})
    cdp.on('Fetch.requestPaused',intercept)
    cdp.send('Fetch.enable',{'patterns':[{'urlPattern':endpoint,'requestStage':'Response'}]})
    try:
        yield held, release
    except BaseException as primary:
        try:
            cdp.detach()
        except Exception as cleanup:
            primary.add_note(f"Ошибка закрытия CDP: {type(cleanup).__name__}")
        raise
    else:
        cdp.detach()


def shape_fill_slide(model, sid, expected_src):
    """Номер единственного слайда с нужной фигурой и ожидаемым изображением."""
    matches = [(n, item) for n, slide in enumerate(model.get("slides", []))
               for item in slide.get("items", []) if str(item.get("id")) == str(sid)]
    if len(matches) != 1:
        return None
    n, item = matches[0]
    if item.get("type") != "shape" or "isFilled" not in item:
        return None
    image = item.get("backgroundImage")
    if expected_src is None:
        return n if item["isFilled"] is False and not image else None
    actual = image if isinstance(image, str) else None
    return n if (item["isFilled"] is True and actual and
                 actual.lstrip("/") == expected_src.lstrip("/")) else None
