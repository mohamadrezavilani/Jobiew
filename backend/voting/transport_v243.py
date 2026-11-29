"""Prepared form transport; intentionally NOT registered in production urls.

A provider-specific integration and independent acceptance must first be
implemented and reviewed. Browser data can never attest identity. Until then
even enabling every environment switch cannot open this transport.
"""
import os
from django.http import JsonResponse, Http404
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from criteria_v2.registry import axes_for
from .identity_digest_v219 import identity_fingerprint_ready
from .six_votes_v213 import cast_six_vote, six_voting_enabled, validate_six_scores
from .services import VoteDenied

PROVIDER_ADAPTER_IMPLEMENTED = False
MAX_BODY_BYTES = 4096


def transport_ready():
    return (PROVIDER_ADAPTER_IMPLEMENTED
            and os.environ.get('JOBIEW_PUBLIC_VOTE_TRANSPORT_V243_ENABLED', '0') == '1'
            and os.environ.get('JOBIEW_IDENTITY_BINDING_INTERNAL_ENABLED', '0') == '1'
            and six_voting_enabled()
            and identity_fingerprint_ready())


def parse_vote_form(form):
    """Strict form contract; no untrusted identity, free text or extra fields."""
    if any(len(values) != 1 for _, values in form.lists()):
        raise VoteDenied('Repeated field')
    kind = form.get('kind')
    if kind not in ('work', 'interview'):
        raise VoteDenied('Invalid scope')
    family = form.get('family') or None
    expected = {'score_' + a.key for a in axes_for(kind)}
    required = expected | {'kind', 'idempotency_key', 'confirm'}
    allowed = required | {'family', 'csrfmiddlewaretoken'}
    if not required.issubset(form.keys()) or not set(form.keys()).issubset(allowed):
        raise VoteDenied('Invalid fields')
    if form['confirm'] != 'yes':
        raise VoteDenied('Confirmation required')
    scores = {}
    for axis in axes_for(kind):
        raw = form['score_' + axis.key]
        if raw not in ('', '1','2','3','4','5','6','7','8','9','10'):
            raise VoteDenied('Invalid score')
        scores[axis.key] = int(raw) if raw else None
    return {'source_kind':kind, 'job_family':family,
            'scores':validate_six_scores(kind, scores, family=family),
            'idempotency_key':form['idempotency_key']}


def _response(payload, status):
    response = JsonResponse(payload, status=status, json_dumps_params={'ensure_ascii':False})
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['X-Robots-Tag'] = 'noindex, noarchive'
    return response


@never_cache
@require_POST
@csrf_protect
def submit_candidate(request, pk):
    # Not registered as a URL. Future adapter approval must precede wiring.
    if not transport_ready():
        raise Http404('Direct voting unavailable')
    if not request.is_secure():
        return _response({'error':'secure_connection_required'}, 403)
    if not request.user.is_authenticated or not request.user.is_active:
        return _response({'error':'verified_account_required'}, 403)
    if request.content_type != 'application/x-www-form-urlencoded':
        return _response({'error':'invalid_form'}, 400)
    try:
        length = int(request.META.get('CONTENT_LENGTH', '0'))
    except (TypeError, ValueError):
        return _response({'error':'invalid_form'}, 400)
    if not 1 <= length <= MAX_BODY_BYTES or not 1 <= len(pk) <= 24:
        return _response({'error':'invalid_form'}, 400)
    try:
        payload = parse_vote_form(request.POST)
    except VoteDenied:
        return _response({'error':'invalid_form'}, 400)
    try:
        _, replayed = cast_six_vote(user=request.user, company_id=pk, **payload)
    except VoteDenied:
        return _response({'error':'vote_not_accepted'}, 409)
    # No user/revision/provider/digest or previous scores are returned.
    return _response({'accepted':True,'replayed':replayed}, 200 if replayed else 201)
