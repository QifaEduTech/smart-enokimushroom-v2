from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.desktop import mount_desktop


def test_desktop_static_does_not_shadow_api_or_mobile(tmp_path):
    app = FastAPI()

    @app.get('/api/example')
    def example():
        return {'ok': True}

    assert not mount_desktop(app, tmp_path)
    target = tmp_path / 'desktop' / 'dist'
    target.mkdir(parents=True)
    (target / 'index.html').write_text('<h1>desktop</h1>', encoding='utf-8')
    assert mount_desktop(app, tmp_path)
    client = TestClient(app)
    assert client.get('/').text == '<h1>desktop</h1>'
    assert client.get('/desk', follow_redirects=False).headers['location'] == '/desktop/'
    assert client.get('/legacy', follow_redirects=False).headers['location'] == '/desktop/'
    assert client.get('/legacy/desk', follow_redirects=False).headers['location'] == '/desktop/'
    assert client.get('/api/example').json() == {'ok': True}
    assert client.get('/desktop/missing.js').status_code == 404
