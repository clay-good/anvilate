"""The fetch-on-first-use flow: consent, checksum, provenance, and offline afterwards.

Every test here runs without a network. The transport is an argument, so a fetch is a
call to a function that returns bytes — which is also how the refusals are exercised:
a mirror serving something else is a lambda returning other bytes.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from anvilate.fetch import (
    ConsentRequired,
    DatasetRecipe,
    FetchProvenance,
    IntegrityError,
    attribution,
    cache_root,
    cached_dataset,
    fetch_dataset,
)

_PAYLOAD = b"case_id,material\nbookshelf,timber\n"


def _recipe(**overrides) -> DatasetRecipe:
    fields = {
        "name": "cases.csv",
        "url": "https://example.invalid/cases.csv",
        "sha256": hashlib.sha256(_PAYLOAD).hexdigest(),
        "license": "CC-BY-4.0",
        "source": "The example benchmark's case index",
        "redistributable": False,
    }
    fields.update(overrides)
    return DatasetRecipe(**fields)


def test_a_fetch_without_consent_is_refused_and_says_what_it_would_have_downloaded(tmp_path):
    from anvilate.refusal import RefusalError

    with pytest.raises(ConsentRequired) as refused:
        fetch_dataset(_recipe(), retrieved="2026-08-27", cache_dir=tmp_path)
    message = str(refused.value)
    # The caller has to ask a person, so the refusal carries what the person needs.
    assert "https://example.invalid/cases.csv" in message
    assert "CC-BY-4.0" in message
    assert isinstance(refused.value, RefusalError)
    assert isinstance(refused.value, RuntimeError), "the public exception hierarchy changed"
    assert len(refused.value.remedies) == 1
    remedy = refused.value.remedies[0]
    assert remedy.action == "obtain explicit consent"
    assert remedy.subject == "the download of dataset cases.csv"
    assert "the user" in remedy.source
    assert "https://example.invalid/cases.csv" in remedy.source
    assert "CC-BY-4.0" in remedy.source
    assert not list(tmp_path.iterdir()), "a refused fetch wrote something"


def test_a_consented_fetch_caches_the_payload_with_its_provenance(tmp_path):
    path, provenance = fetch_dataset(
        _recipe(),
        retrieved="2026-08-27",
        consent=True,
        cache_dir=tmp_path,
        opener=lambda url: _PAYLOAD,
    )
    assert path.read_bytes() == _PAYLOAD
    assert provenance.license == "CC-BY-4.0"
    assert provenance.retrieved == "2026-08-27"
    assert provenance.redistributable is False

    sidecar = tmp_path / "cases.csv.provenance.json"
    written = json.loads(sidecar.read_text())
    assert written["url"] == "https://example.invalid/cases.csv"
    assert written["sha256"] == hashlib.sha256(_PAYLOAD).hexdigest()
    # The record is the cache's own, not the running build's recipe.
    assert FetchProvenance.model_validate(written) == provenance


def test_every_lookup_after_the_first_is_offline(tmp_path):
    def _once(url: str) -> bytes:
        return _PAYLOAD

    fetch_dataset(_recipe(), retrieved="2026-08-27", consent=True, cache_dir=tmp_path, opener=_once)

    def _refuse(url: str) -> bytes:
        raise AssertionError("the cached dataset was fetched again")

    # No consent either: a cached dataset is a read, not a download.
    path, provenance = fetch_dataset(
        _recipe(), retrieved="2026-08-28", cache_dir=tmp_path, opener=_refuse
    )
    assert path.read_bytes() == _PAYLOAD
    # The retrieval date is the one it was actually fetched on, not today's argument.
    assert provenance.retrieved == "2026-08-27"


def test_a_payload_that_is_not_the_digest_is_refused_and_nothing_is_written(tmp_path):
    with pytest.raises(IntegrityError) as refused:
        fetch_dataset(
            _recipe(),
            retrieved="2026-08-27",
            consent=True,
            cache_dir=tmp_path,
            opener=lambda url: _PAYLOAD[:-1],
        )
    assert "as downloaded" in str(refused.value)
    remedy = refused.value.remedies[0]
    assert remedy.action == "verify and retry"
    assert remedy.subject == "the cases.csv dataset recipe and payload"
    assert _recipe().sha256 in remedy.source
    assert not list(tmp_path.iterdir()), "a failed fetch left a partial file in the cache"


def test_a_cached_payload_that_changed_under_the_cache_is_refused(tmp_path):
    fetch_dataset(
        _recipe(),
        retrieved="2026-08-27",
        consent=True,
        cache_dir=tmp_path,
        opener=lambda url: _PAYLOAD,
    )
    (tmp_path / "cases.csv").write_bytes(_PAYLOAD + b"chair,PLA\n")
    with pytest.raises(IntegrityError, match="in the cache") as refused:
        cached_dataset(_recipe(), cache_dir=tmp_path)
    assert refused.value.remedies[0].action == "delete and refetch"
    assert refused.value.remedies[0].subject == "the cached cases.csv payload"


def test_a_payload_with_no_provenance_beside_it_is_refused(tmp_path):
    (tmp_path / "cases.csv").write_bytes(_PAYLOAD)
    with pytest.raises(IntegrityError, match="provenance"):
        cached_dataset(_recipe(), cache_dir=tmp_path)


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("sha256", "not-a-digest", "64 lowercase hex"),
        ("sha256", "A" * 64, "64 lowercase hex"),
        ("name", "../escape", "file-safe"),
        ("name", "nested/name", "file-safe"),
        ("url", "http://example.invalid/cases.csv", "https"),
    ],
)
def test_a_recipe_that_could_not_verify_or_could_write_outside_the_cache_is_refused(
    field, value, message
):
    with pytest.raises(ValueError, match=message):
        _recipe(**{field: value})


def test_the_retrieval_date_is_stated_not_read_from_the_clock():
    # The whole package is gated against wall-clock calls because a bundle's digest has
    # to be reproducible; this is the same rule at the field.
    with pytest.raises(ValueError, match="ISO date"):
        FetchProvenance(
            name="cases.csv",
            url="https://example.invalid/cases.csv",
            sha256=hashlib.sha256(_PAYLOAD).hexdigest(),
            license="CC-BY-4.0",
            source="s",
            redistributable=False,
            retrieved="August 2026",
        )


def test_the_cache_root_prefers_the_explicit_path_then_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path / "from-env"))
    assert cache_root(tmp_path / "explicit") == tmp_path / "explicit"
    assert cache_root() == tmp_path / "from-env"
    monkeypatch.delenv("ANVILATE_DATA_HOME")
    assert cache_root().parts[-2:] == ("anvilate", "datasets")


def test_nothing_in_the_module_reads_the_clock_or_the_network_by_default():
    """The two dependencies this flow must not acquire quietly.

    A wall-clock call would break the reproducible digest the attestation layer rests on,
    and an import-time network call would make an offline build hang rather than refuse.
    """
    import inspect

    from anvilate import fetch

    source = inspect.getsource(fetch)
    for forbidden in ("datetime.now", "date.today", "time.time"):
        assert forbidden not in source
    # The network stack is imported inside the functions that use it, so importing this
    # module — or using it with an injected opener — pulls in none of it. Asserted as the
    # claim and not as one import's spelling: this used to name `from urllib.request import
    # urlopen`, and tightening the transport against a redirect off https (which is what
    # replaced that line) failed a test about import-time side effects.
    urllib_lines = [line for line in source.splitlines() if "urllib" in line]
    assert urllib_lines, (
        "the module no longer reaches urllib at all; this gate is describing nothing"
    )
    assert all(line.startswith(" ") for line in urllib_lines), [
        line for line in urllib_lines if not line.startswith(" ")
    ]


def test_a_recipe_pointed_at_a_new_version_refuses_the_stale_cache(tmp_path):
    """The likeliest integrity failure is not tampering, it is a bumped recipe.

    The cache is keyed by name, so a recipe that has been re-pointed at a new release
    with the same filename must not read the old payload back as though it were the new
    one — and the message has to say that, because that is the case a caller will hit.
    """
    fetch_dataset(
        _recipe(),
        retrieved="2026-08-27",
        consent=True,
        cache_dir=tmp_path,
        opener=lambda url: _PAYLOAD,
    )
    bumped = _recipe(sha256=hashlib.sha256(_PAYLOAD + b"v2\n").hexdigest())
    with pytest.raises(IntegrityError, match="pointed at a new version"):
        cached_dataset(bumped, cache_dir=tmp_path)


def test_the_attribution_line_carries_the_credit_the_licence_asks_for(tmp_path):
    _path, provenance = fetch_dataset(
        _recipe(),
        retrieved="2026-08-27",
        consent=True,
        cache_dir=tmp_path,
        opener=lambda url: _PAYLOAD,
    )
    line = attribution(provenance)
    for expected in (
        "The example benchmark's case index",
        "https://example.invalid/cases.csv",
        "CC-BY-4.0",
        "2026-08-27",
    ):
        assert expected in line
    # And the fact a bundle's reader most needs about a source we may read and not ship.
    assert "never shipped" in line
    shippable = FetchProvenance(**{**provenance.model_dump(), "redistributable": True})
    assert "never shipped" not in attribution(shippable)
    assert "redistributable" in attribution(shippable)


def test_an_empty_cache_path_is_a_mistake_rather_than_the_current_directory():
    # `Path("")` is `.`, so a caller who computed a path badly would write the cache into
    # whatever directory the process happens to be in.
    with pytest.raises(ValueError, match="empty cache path"):
        cache_root("")


# --- the default transport, over the network, opt-in ------------------------------------


_D_SI_FORMAT = DatasetRecipe(
    name="SI_Format.xsd",
    # The version is in the path, so this URL is a fixed document rather than a moving
    # "latest" — which is what makes a pinned digest a check rather than a nuisance.
    url="https://ptb.de/si/v2.2.1/SI_Format.xsd",
    sha256="a6483bc3f22b7a5193912d4699ec2462de4ca3f069762300e4f749e54653a2e8",
    license="PTB, published for use with the DCC schema",
    source="PTB D-SI unit format schema v2.2.1",
    redistributable=False,
)


def test_the_default_transport_fetches_and_verifies_a_real_document(tmp_path):
    """Every other test here injects the transport, which is what keeps them offline —
    and leaves the one line that actually opens a socket unexercised.

    So this is the QIF/DCC pattern: opt-in, skipped unless the network is allowed, and
    run by the scheduled CI job that already downloads this exact schema. It is also a
    live check of the recipe's own claim — if PTB republishes v2.2.1 with different
    bytes, the digest here says so.
    """
    import os

    if not os.environ.get("ANVILATE_ALLOW_NETWORK"):
        pytest.skip("set ANVILATE_ALLOW_NETWORK=1 to exercise the real transport")

    path, provenance = fetch_dataset(
        _D_SI_FORMAT, retrieved="2026-08-27", consent=True, cache_dir=tmp_path
    )
    assert path.read_bytes().startswith(b"<?xml")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == _D_SI_FORMAT.sha256
    assert "not redistributable" in attribution(provenance)

    # And the second call is a read: the transport would raise if it were used again.
    def _refuse(url: str) -> bytes:
        raise AssertionError("the cached schema was fetched again")

    again, _ = fetch_dataset(
        _D_SI_FORMAT, retrieved="2026-08-27", cache_dir=tmp_path, opener=_refuse
    )
    assert again == path


def test_a_provenance_sidecar_that_is_not_utf8_text_is_refused_like_a_missing_one(tmp_path):
    """A sidecar present and undecodable is the same fact as one absent: nothing can say
    where the payload came from. `read_text` raises `UnicodeDecodeError` — a `ValueError`, not
    an `IntegrityError` — out of a function documented to refuse with `IntegrityError`, so the
    caller's guard did not see it."""
    (tmp_path / "cases.csv").write_bytes(_PAYLOAD)
    (tmp_path / "cases.csv.provenance.json").write_bytes(b"\xff\xfe{\x00}\x00")
    with pytest.raises(IntegrityError, match="not UTF-8 text"):
        cached_dataset(_recipe(), cache_dir=tmp_path)


def test_an_invalid_provenance_sidecar_is_one_structured_integrity_refusal(tmp_path):
    """A readable sidecar can still be unusable; callers get the documented exception."""
    from anvilate.refusal import RefusalError

    (tmp_path / "cases.csv").write_bytes(_PAYLOAD)
    (tmp_path / "cases.csv.provenance.json").write_text('{"name": "cases.csv"}')

    with pytest.raises(IntegrityError, match="not valid fetch provenance") as refused:
        cached_dataset(_recipe(), cache_dir=tmp_path)

    # Which fields the sidecar lacks, and not the validation library's report of it.
    assert "Field required" in str(refused.value)
    assert "errors.pydantic.dev" not in str(refused.value)
    assert "validation error" not in str(refused.value)
    assert isinstance(refused.value, RefusalError)
    assert isinstance(refused.value, RuntimeError), "the public exception hierarchy changed"
    assert len(refused.value.remedies) == 1
    remedy = refused.value.remedies[0]
    assert remedy.action == "delete and refetch"
    assert remedy.subject == "the cached cases.csv payload and invalid provenance sidecar"
    assert _recipe().url in remedy.source


def test_a_copy_cannot_put_a_recipe_where_its_validators_refuse_to():
    """`model_copy` runs no validators, and `name` is the one that matters.

    Its validator exists because the name becomes a path in the download cache, so a separator
    or a traversal in it is a write *outside* the cache — and a copy produced exactly the recipe
    the validator was written to refuse. The same bypass reached `sha256`, giving a recipe whose
    digest verifies nothing, and `url`, putting the transport back to http after the constructor
    had insisted on https.

    Found by widening the census in `tests/test_revalidated_copy.py`, which read only
    `mode="after"` model validators — so a class whose whole invariant is a *field* validator
    read as a class with nothing to protect. Five models were in that blind spot.
    """
    recipe = _recipe()
    for field, value, complaint in (
        ("name", "../escape", "file-safe"),
        ("name", "nested/name", "file-safe"),
        ("sha256", "not-a-digest", "64 lowercase hex"),
        ("url", "http://example.invalid/cases.csv", "https"),
    ):
        with pytest.raises(ValueError, match=complaint):
            recipe.model_copy(update={field: value})

    # A copy that changes nothing is still free, and one that stays legal still works.
    assert recipe.model_copy() == recipe
    assert recipe.model_copy(update={"redistributable": False}).redistributable is False


def test_a_copy_cannot_backdate_provenance_to_something_that_is_not_a_date():
    """The retrieval date is the caller's stated fact and the whole module refuses to read a
    clock for it, so a copy must not be the way a non-date gets in."""
    provenance = FetchProvenance(
        name="cases.csv",
        url=_recipe().url,
        sha256=_recipe().sha256,
        license="CC0-1.0",
        source="a test",
        redistributable=True,
        retrieved="2026-01-01",
    )
    with pytest.raises(ValueError, match="ISO date"):
        provenance.model_copy(update={"retrieved": "yesterday"})


@pytest.mark.parametrize("interrupted_write", [1, 2])
def test_a_fetch_interrupted_while_caching_leaves_nothing_that_reads_as_cached(
    tmp_path, monkeypatch, interrupted_write
):
    """The payload and its sidecar were written in place, one after the other. A Ctrl-C
    between them, or inside the payload, left a cache that refused every later read until
    somebody deleted files by hand. Each is staged and renamed, sidecar first, so the
    payload's presence means the record is whole: an interruption reads as not fetched."""
    import os

    from anvilate import fetch as module

    real_replace, calls = os.replace, []

    def interrupting_replace(source, destination):  # type: ignore[no-untyped-def]
        calls.append(destination)
        if len(calls) == interrupted_write:
            raise KeyboardInterrupt
        real_replace(source, destination)

    monkeypatch.setattr(module.os, "replace", interrupting_replace)
    with pytest.raises(KeyboardInterrupt):
        fetch_dataset(
            _recipe(),
            retrieved="2026-10-05",
            consent=True,
            cache_dir=tmp_path,
            opener=lambda url: _PAYLOAD,
        )
    monkeypatch.setattr(module.os, "replace", real_replace)

    assert cached_dataset(_recipe(), cache_dir=tmp_path) is None
    path, provenance = fetch_dataset(
        _recipe(),
        retrieved="2026-10-05",
        consent=True,
        cache_dir=tmp_path,
        opener=lambda url: _PAYLOAD,
    )
    assert path.read_bytes() == _PAYLOAD and provenance.retrieved == "2026-10-05"
    root = module.cache_root(tmp_path)
    files = sorted(p for p in tmp_path.rglob("*") if p.is_file())
    assert files == sorted([path, module._provenance_path(_recipe(), root)]), files


def _redirect_handler():
    from urllib.request import HTTPRedirectHandler

    from anvilate.fetch import _https_only_opener

    return next(
        handler
        for handler in _https_only_opener().handlers
        if isinstance(handler, HTTPRedirectHandler)
    )


def test_a_redirect_off_https_is_refused_rather_than_followed():
    """`DatasetRecipe.url` requires https, and that rule covers the first URL only.

    urllib's own redirect handler permits http, https, ftp and a bare scheme, so a server
    answering `301 Location: http://...` had the rest of the download followed in plaintext
    — the condition S310 flags, under a comment saying the validator had ruled it out. The
    digest still catches substituted bytes; what was untrue was the transport this code
    claimed to use.
    """
    from urllib.request import Request

    from anvilate.fetch import TransportRefused

    handler = _redirect_handler()
    request = Request("https://example.org/dataset.zip")  # noqa: S310 - never opened here
    for refused in ("http://example.org/dataset.zip", "ftp://example.org/dataset.zip"):
        with pytest.raises(TransportRefused, match="which is not https") as raised:
            handler.redirect_request(request, None, 301, "Moved", request.headers, refused)
        # The library's own refusal, not urllib's HTTPError: a user who ran `anvilate fetch`
        # should not meet a traceback from a module they did not call, and the refusal list
        # reads a message from a raise's first argument, which HTTPError's is not.
        assert refused in str(raised.value)
        # The lever a caller actually holds: the recipe's own `url` field, which is what
        # `_https_only` names when it refuses the first URL for the same reason.
        (remedy,) = raised.value.remedies
        assert remedy.subject == "url" and "https" in remedy.source


def test_a_redirect_that_stays_on_https_is_followed():
    """The gate above would also pass if nothing were followed at all."""
    from urllib.request import Request

    handler = _redirect_handler()
    request = Request("https://example.org/a")  # noqa: S310 - never opened here
    moved = handler.redirect_request(
        request, None, 301, "Moved", request.headers, "https://cdn.example.org/b"
    )
    assert moved is not None
    assert moved.full_url == "https://cdn.example.org/b"


def test_the_default_transport_is_the_opener_that_refuses_the_downgrade():
    """The handler is only worth anything if the download goes through it."""
    import inspect

    from anvilate import fetch

    source = inspect.getsource(fetch._https_get)
    assert "_https_only_opener()" in source
    assert "urlopen" not in source, (
        "the default transport is back on a bare urlopen, which follows a redirect off https"
    )
    # And the final URL is checked too, for a hop no handler saw.
    assert "not https" in source
