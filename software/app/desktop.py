"""Serve the compiled Vue desktop on the existing application origin."""
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles


def mount_desktop(app, root):
    directory = root / 'desktop' / 'dist'
    if not (directory / 'index.html').is_file():
        return False
    app.mount('/desktop', StaticFiles(directory=directory, html=True), name='desktop')

    @app.get('/', include_in_schema=False)
    @app.get('/desk', include_in_schema=False)
    @app.get('/legacy', include_in_schema=False)
    @app.get('/legacy/', include_in_schema=False)
    @app.get('/legacy/{path:path}', include_in_schema=False)
    def desktop_entry():
        return RedirectResponse('/desktop/')

    return True
