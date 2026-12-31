from unittest.mock import Mock

import pytest

from tests.ui.helpers.pending_shape_upload import hold_shape_upload, shape_fill_slide


def setup_cdp(page):
    cdp=page.context.new_cdp_session.return_value
    cdp.send.return_value={'body':'{"success":true,"src":"/image.png"}','base64Encoded':False}
    return cdp


def test_upstream_result_is_not_visible_until_release():
    page=Mock(url='http://127.0.0.1/editor');cdp=setup_cdp(page)
    with hold_shape_upload(page) as (held,release):
        assert cdp.send.call_args.args[1]['patterns']==[{'urlPattern':'http://127.0.0.1/library/add','requestStage':'Response'}]
        callback=cdp.on.call_args.args[1];callback({'requestId':'A','responseStatusCode':200,'request':{'method':'POST'}})
        assert held and not any(c.args[0]=='Fetch.continueRequest' for c in cdp.send.call_args_list)
        release();cdp.send.assert_called_with('Fetch.continueRequest',{'requestId':'A'})
        with pytest.raises(AssertionError): release()
    cdp.detach.assert_called_once()


def test_invalid_upstream_cannot_be_reported_as_delivered():
    page=Mock(url='http://127.0.0.1/editor');cdp=setup_cdp(page)
    with pytest.raises(AssertionError), hold_shape_upload(page) as (_,release):
        cdp.on.call_args.args[1]({'requestId':'A','responseStatusCode':400,'request':{'method':'POST'}});release()
    cdp.detach.assert_called_once()


def test_ambiguous_delivery_is_not_retried_and_cleanup_keeps_primary_error():
    page = Mock(url='http://127.0.0.1/editor')
    cdp = setup_cdp(page)
    primary = RuntimeError('delivery acknowledgement lost')
    def send(command, params):
        if command == 'Fetch.continueRequest':
            raise primary
        return {'body':'{"success":true,"src":"/image.png"}','base64Encoded':False}
    cdp.send.side_effect = send
    cdp.detach.side_effect = RuntimeError('session closed')
    with pytest.raises(RuntimeError) as caught, hold_shape_upload(page) as (_, release):
        cdp.on.call_args.args[1]({'requestId':'A','responseStatusCode':200,'request':{'method':'POST'}})
        try:
            release()
        except RuntimeError:
            with pytest.raises(AssertionError, match='Нет реального ответа'):
                release()
            raise
    assert caught.value is primary
    assert [c.args[0] for c in cdp.send.call_args_list].count('Fetch.continueRequest') == 1
    cdp.detach.assert_called_once()


def test_replacement_can_finish_while_first_response_is_held():
    page=Mock(url='http://127.0.0.1/editor');cdp=setup_cdp(page)
    with hold_shape_upload(page,allow_replacement=True) as (held,release):
        for rid in ('A','B'): cdp.on.call_args.args[1]({'requestId':rid,'responseStatusCode':200,'request':{'method':'POST'}})
        cdp.send.assert_called_with('Fetch.continueRequest',{'requestId':'B'})
        assert held[0]['requestId']=='A';release()


def test_saved_fill_requires_exact_shape_and_latest_file():
    shape = dict(type="shape",id=12,isFilled=True,backgroundImage="/blue.png")
    model = {"slides":[{"items":[]},{"items":[shape]}]}
    assert shape_fill_slide(model,"12","blue.png")==1
    assert shape_fill_slide(model,"12","orange.png") is None
    assert shape_fill_slide(model,"12",None) is None
    shape["isFilled"]=False
    assert shape_fill_slide(model,"12",None) is None
    shape["backgroundImage"]=None
    assert shape_fill_slide(model,"12",None)==1
    assert shape_fill_slide(model,"13",None) is None
    model["slides"][0]["items"].append(dict(shape))
    assert shape_fill_slide(model,"12",None) is None
