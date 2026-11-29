from django.contrib import admin
from django.forms import ModelForm
from django.urls import reverse
from django.utils.html import format_html
from .models import ExperienceReviewEvent, PublicExperience, ExperienceJobFamilyEvent
from .job_families_v211 import job_title_digest


@admin.register(PublicExperience)
class PublicExperienceAdmin(admin.ModelAdmin):
    list_display = ('company', 'source_kind', 'short_title', 'published_jalali',
                    'copyright_review', 'company_attribution_status', 'independence_status',
                    'review_six_and_claude')
    list_filter = ('source_kind', 'copyright_review', 'company_attribution_status', 'independence_status')
    search_fields = ('company__display_name', 'title', 'source_url')
    readonly_fields = tuple(f.name for f in PublicExperience._meta.fields)
    list_select_related = ('company',)
    list_per_page = 40

    @admin.display(description='عنوان')
    def short_title(self, obj):
        return obj.title[:90]

    @admin.display(description='متن، GPT-6 و Claude')
    def review_six_and_claude(self, obj):
        return format_html('<a href="{}">مشاهده و بررسی</a>',
                           reverse('admin:companies_company_experience_detail',
                                   args=[obj.company_id, obj.pk]))

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ExperienceReviewEvent)
class ExperienceReviewEventAdmin(admin.ModelAdmin):
    list_display = ('experience', 'review_field', 'decision', 'reviewer', 'created_at')
    list_filter = ('review_field', 'decision', 'created_at')
    search_fields = ('experience__source_url', 'experience__company__display_name', 'rationale')
    readonly_fields = ('reviewer', 'created_at')
    exclude = ('reviewer',)
    autocomplete_fields = ('experience',)

    def save_model(self, request, obj, form, change):
        if change:
            raise ValueError('Review history cannot be edited; create another decision.')
        obj.reviewer = request.user
        obj.save()

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ExperienceJobFamilyDecisionForm(ModelForm):
    """Populate immutable provenance before the ModelForm model-clean phase.

    Admin validates its ModelForm *before* save_model(), so setting these
    fields only in save_model() causes every normal add to be rejected.
    The model still locks/rechecks the current source during save.
    """
    class Meta:
        model = ExperienceJobFamilyEvent
        fields = ('experience', 'family', 'reason')

    def clean(self):
        data = super().clean()
        experience = data.get('experience')
        if experience is not None:
            self.instance.experience = experience
            self.instance.source_content_sha256 = experience.content_sha256
            self.instance.job_title_sha256 = job_title_digest(experience.job_title)
        return data


@admin.register(ExperienceJobFamilyEvent)
class ExperienceJobFamilyEventAdmin(admin.ModelAdmin):
    """One-step manual assignment, never silently guessed from a job title."""
    form = ExperienceJobFamilyDecisionForm
    list_display = ('experience', 'family', 'version', 'reviewer', 'created_at')
    list_filter = ('family', 'created_at')
    search_fields = ('experience__job_title', 'experience__company__display_name',
                     'experience__source_url')
    autocomplete_fields = ('experience',)
    fields = ('experience', 'family', 'reason')
    list_select_related = ('experience', 'reviewer')
    list_per_page = 40

    def save_model(self, request, obj, form, change):
        if change:
            raise ValueError('Job-family history is append-only; create a new decision.')
        current = PublicExperience.objects.get(pk=obj.experience_id)
        obj.reviewer = request.user
        obj.source_content_sha256 = current.content_sha256
        obj.job_title_sha256 = job_title_digest(current.job_title)
        obj.save()  # Locks/rechecks source in its own atomic transaction.

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
