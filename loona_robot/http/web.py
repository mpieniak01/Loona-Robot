"""One Web Pilot mounted by the standalone app or the Venom module."""

from html import escape
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from .router import API, LoonaRoute

WEB = Path(__file__).resolve().parents[1] / "web"
MEDIA_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "SAMEORIGIN",
    "Permissions-Policy": "camera=(), microphone=(self)",
    "Referrer-Policy": "no-referrer",
}


def create_web_router(
    controller, *, prefix="", api_prefix=API, passive_status=False, standalone_setup=True
):
    """Serve the shared panel. The UI URL ends in a slash for relative assets."""

    router = APIRouter(prefix=prefix, route_class=LoonaRoute)
    api_meta = f'name="loona-api-prefix" content="{escape(api_prefix, quote=True)}"'

    def template(name):
        return ((WEB / name).read_text(encoding="utf-8")
                .replace('name="loona-api-prefix" content="/api/v1"', api_meta, 1))

    @router.get("/", include_in_schema=False)
    def panel():
        content = template("index.html")
        if passive_status:
            content = content.replace('name="loona-passive-status" content="false"',
                                      'name="loona-passive-status" content="true"', 1)
        if not standalone_setup:
            content = content.replace('name="loona-standalone-setup" content="true"',
                                      'name="loona-standalone-setup" content="false"', 1)
        return HTMLResponse(content, headers={"Cache-Control": "no-store"})

    @router.get("/panel.css", include_in_schema=False)
    def stylesheet():
        return FileResponse(WEB / "panel.css", media_type="text/css")

    @router.get("/panel.js", include_in_schema=False)
    def javascript():
        return FileResponse(WEB / "panel.js", media_type="text/javascript")

    @router.get("/i18n.js", include_in_schema=False)
    def translations():
        return FileResponse(WEB / "i18n.js", media_type="text/javascript")

    @router.get("/media/", include_in_schema=False)
    def media_page(peer: str):
        if controller.get_media(peer) is None:
            raise HTTPException(410, "Ta sesja audio i wideo jest już zamknięta.")
        return HTMLResponse(template("media.html"), headers=MEDIA_HEADERS)

    @router.get("/docs", include_in_schema=False, response_class=HTMLResponse)
    def reference(request: Request, lang: Literal["pl", "en"] = "pl"):
        english = lang == "en"
        entries = (
            f"<tr><td><strong>{method.upper()}</strong></td><td><code>{escape(path)}</code></td>"
            f"<td>{escape(operation.get('summary' if english else 'description', ''))}</td></tr>"
            for path, methods in request.app.openapi()["paths"].items()
            if path.startswith(api_prefix + "/")
            for method, operation in methods.items() if isinstance(operation, dict)
        )
        schema = request.app.openapi_url
        schema_label = "OpenAPI 3.1 specification in JSON" if english else "Specyfikacja OpenAPI 3.1 w JSON"
        schema_link = f'<p><a href="{escape(schema, quote=True)}">{schema_label}</a>.</p>' if schema else ""
        panel_label = "Loona panel" if english else "Panel Loona"
        accepted = ("HTTP 202 means the command was accepted. The <code>Location</code> header points to its status."
                    if english else
                    "Odpowiedź 202 oznacza przyjęcie polecenia. Nagłówek <code>Location</code> wskazuje jego stan.")
        titles = ("Method", "Path", "Operation") if english else ("Metoda", "Ścieżka", "Operacja")
        return f'<!doctype html><html lang="{lang}">' + """<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Loona API</title>
<style>
body{margin:2rem auto;padding:0 1rem;max-width:70rem;font:1rem/1.5 system-ui;color:#e5eceb;background:#141d20}
a{color:#8ce8ce} table{width:100%;border-collapse:collapse}
td,th{padding:.6rem;text-align:left;border-bottom:1px solid #435157} code{overflow-wrap:anywhere}
</style>
""" + (f'<main><a href="./?lang={lang}">{panel_label}</a><h1>Loona API</h1>'
       f"{schema_link}<p>{accepted}</p>"
       f"<table><thead><tr><th>{titles[0]}</th><th>{titles[1]}</th><th>{titles[2]}</th></tr></thead><tbody>"
       + "".join(entries) + "</tbody></table></main></html>")

    return router
