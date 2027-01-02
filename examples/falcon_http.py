"""HTTP response helpers shared by the Falcon example and its conformance adapter."""

import json
import re
from html import escape
from http import HTTPStatus

import falcon
from blake3 import blake3


def refuse(resp, status, message):
    resp.status = status
    resp.content_type = "text/plain"
    resp.text = message


def select(req, resp, faces):
    """An explicit face overrides Accept; exact names win equal-quality ties."""
    resp.append_header("Vary", "Accept")
    explicit = req.get_param_as_list("as")
    if explicit is not None:
        if len(explicit) != 1:
            refuse(resp, 400, "Specify the as parameter only once.")
            return None
        selected = explicit[0]
    else:
        selected = req.client_prefers(faces)
        accept = req.get_header("Accept") or ""
        ranges = [part.split(";", 1)[0].strip().lower() for part in accept.split(",")]
        if selected is None and not any(
            re.fullmatch(r"[\w!#$&^_.+*~-]+/[\w!#$&^_.+*~-]+", r) for r in ranges
        ):
            selected = next(iter(faces))
        if selected is not None:
            try:
                quality = falcon.mediatypes.quality(selected, accept or "*/*")
            except ValueError:
                return selected
            for face in faces:
                if face.lower() in ranges and falcon.mediatypes.quality(face, accept) == quality:
                    selected = face
                    break
    if selected not in faces:
        refuse(resp, 406, "Choose one of these media types: " + ", ".join(faces))
        return None
    return selected


def validator(media_type, data):
    return falcon.ETag(blake3(media_type.encode() + b"\0" + data).hexdigest())


def preconditions(req, resp, tag):
    """Compare If-Match strongly and If-None-Match weakly on the selected view."""
    # Falcon returns a plain string for * and an ETag (a str subclass) for "*".
    if req.if_match and not any(type(t) is str or t.strong_compare(tag) for t in req.if_match):
        refuse(resp, 412, "The resource changed. Read it again before retrying.")
        return False
    if any(type(t) is str or t == tag for t in req.if_none_match or []):
        if req.method in ("GET", "HEAD"):
            resp.status = 304
        else:
            refuse(resp, 412, "The resource already matches the supplied tag.")
        return False
    return True


def send_read(req, resp, faces):
    """Serve the selected bytes. Falcon suppresses the body for HEAD and 304."""
    selected = select(req, resp, faces)
    if selected is None:
        return
    data = faces[selected]
    tag = validator(selected, data)
    if preconditions(req, resp, tag):
        resp.content_type = selected
        resp.data = data
    resp.etag = tag


def send_error(req, resp, status, message, default_face="application/json"):
    """Keep the wire refusal in each error representation."""
    title = HTTPStatus(status).phrase
    resp.status = status
    resp.append_header("Vary", "Accept")
    face = req.client_prefers(
        ("text/plain", "text/html", "application/problem+json", "application/json")
    )
    accept = req.get_header("Accept") or ""
    ranges = [part.split(";", 1)[0].strip().lower() for part in accept.split(",")]
    if (
        not accept.strip()
        or accept.strip() == "*/*"
        or (
            face is None
            and not any(re.fullmatch(r"[\w!#$&^_.+*~-]+/[\w!#$&^_.+*~-]+", r) for r in ranges)
        )
    ):
        face = default_face
    if face == "text/html":
        resp.content_type = face
        resp.text = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{status} {title}</title></head><body><main><h1>{status} {title}</h1>"
            f"<p>{escape(message)}</p></main></body></html>"
        )
    elif face == "application/json":
        # Preserve Falcon's existing JSON error fields for clients that request them.
        resp.media = {"title": f"{status} {title}", "description": message}
    elif face == "application/problem+json":
        resp.content_type = face
        resp.text = json.dumps(
            {"type": "about:blank", "title": title, "status": status, "detail": message}
        )
    else:
        refuse(resp, status, message)


class Resource:
    patch_type = None

    def methods(self):
        verbs = ("GET", "HEAD", "POST", "PUT", "PATCH", "OPTIONS")
        return ", ".join(v for v in verbs if hasattr(self, "on_" + v.lower()))

    async def on_options(self, req, resp, **params):
        resp.status = 204
        resp.set_header("Allow", self.methods())
        if self.patch_type:
            resp.set_header("Accept-Patch", self.patch_type)


class SecurityHeaders:
    async def process_response(self, req, resp, resource, req_succeeded):
        resp.set_header("X-Content-Type-Options", "nosniff")
        resp.set_header("Referrer-Policy", "no-referrer")
        resp.set_header("Cross-Origin-Opener-Policy", "same-origin")
        resp.set_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )


def merge_patch(document, patch):
    """Return the RFC 7396 result without modifying the stored document."""
    if not isinstance(patch, dict):
        return patch
    result = document.copy() if isinstance(document, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = merge_patch(result.get(key), value)
    return result
