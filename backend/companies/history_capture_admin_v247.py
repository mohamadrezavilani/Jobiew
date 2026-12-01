"""Permission-controlled, current-time proof capture. No history promotion or flag writes."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from urllib.parse import urlencode

from companies.models import Company
from companies.proof_chart_history_v241 import public_history_enabled
from criteria_v2.checkpoint_access_v218 import authorize_checkpoint
from criteria_v2.proof_history_v240 import capture_proof_observation, validated_observations
from experiences.job_families_v211 import JOB_FAMILIES, FAMILY_KEYS

LABELS = {
    'no_current_proof': 'برای این محدوده امتیاز منتشرشدهٔ معتبر وجود ندارد.',
    'invalid_aggregate': 'ساختار محاسبه معتبر نیست؛ ثبت انجام نشد.',
    'already_current': 'همین وضعیت قبلاً ثبت شده است؛ نیازی به ثبت تکراری نیست.',
    'dry_run_would_insert': 'وضعیت فعلی آمادهٔ ثبت مشاهده است.',
    'captured_now': 'مشاهدهٔ واقعی در زمان فعلی ثبت شد.',
    'state_changed': 'وضعیت انتشار تغییر کرده است؛ دوباره بررسی کن.',
}


def history_capture_admin(admin_view, request, object_id):
    if request.method not in ('GET', 'POST'):
        return HttpResponseNotAllowed(['GET', 'POST'])
    authorize_checkpoint(request)
    if not all(request.user.has_perm(p) for p in (
            'criteria_v2.view_criteriapublicscoresnapshot',
            'criteria_v2.add_criteriapublicscoresnapshot',
            'companies.view_company')):
        raise PermissionDenied
    company = get_object_or_404(Company, pk=object_id)
    if not admin_view.has_view_permission(request, company):
        raise PermissionDenied
    params = request.POST if request.method == 'POST' else request.GET
    if len(params.getlist('kind')) > 1 or len(params.getlist('family')) > 1:
        return HttpResponseBadRequest('محدودهٔ مشاهده نامعتبر است.')
    kind = params.get('kind', 'work')
    family = params.get('family', '') or None
    if kind not in ('work', 'interview') or (family and (kind != 'work' or family not in FAMILY_KEYS)):
        return HttpResponseBadRequest('محدودهٔ مشاهده نامعتبر است.')
    scope = {'kind': kind, 'family': family}
    url = reverse('admin:companies_company_history_capture', args=[company.pk])
    if request.method == 'POST':
        if request.POST.get('confirm_capture') != 'yes':
            return HttpResponseBadRequest('ثبت مشاهده نیازمند تأیید صریح است.')
        with transaction.atomic():
            result = capture_proof_observation(company, apply=True, **scope)
            if result['created']:
                admin_view.log_change(request, company,
                    'ثبت مشاهدهٔ واقعی امتیازهای منتشرشده: ' + kind + '/' + (family or 'all'))
        message = LABELS.get(result['reason'], 'ثبت مشاهده انجام نشد.')
        (messages.success if result['created'] else messages.info)(request, message)
        return redirect(url + '?' + urlencode({'kind':kind, 'family':family or ''}))
    result = capture_proof_observation(company, **scope)
    points = validated_observations(company, **scope)
    response = TemplateResponse(request, 'admin/companies/company/history_capture_v247.html', {
        **admin_view.admin_site.each_context(request),
        'title': 'ثبت مشاهدهٔ واقعی امتیازها',
        'company': company, 'kind': kind, 'family': family,
        'family_options': JOB_FAMILIES, 'point_count': len(points),
        'result_label': LABELS.get(result['reason'], 'ثبت امکان‌پذیر نیست.'),
        'can_capture': result['reason'] == 'dry_run_would_insert',
        'public_history_on': public_history_enabled(),
        'workflow_url': reverse('admin:companies_company_workflow', args=[company.pk]),
    })
    response['Cache-Control'] = 'private, no-store, no-cache, must-revalidate'
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    response['Referrer-Policy'] = 'same-origin'
    return response
