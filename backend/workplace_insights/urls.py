from django.contrib import admin
from django.urls import path, include
from criteria_v2 import views as dual_criteria_views
from criteria_v2 import legacy_bridge as dual_legacy_bridge
from companies import views as company_views
from companies import homepage_preview_v219
from companies import home_v210
from companies import profile_v210
from voting.preview_v216 import vote_form_preview
from companies.compare_v210 import compare as compare_companies
from companies import homepage_public_v220
from companies.public_scorecard_v210 import public_scorecard_api
from companies.research_five_criteria_v7 import staff_five_criteria_preview
from companies.research_five_criteria_compare_v12 import staff_five_criteria_compare
from companies.research_five_criteria_analytics_v13 import staff_five_criteria_analytics
from locations.map_asset_proxy_v39 import map_asset
from locations.admin_reverse_geocode_v45 import reverse_address

urlpatterns=[
    path('admin/',admin.site.urls),
    path('internal/homepage-preview/',homepage_preview_v219.preview,name='homepage-preview-v219'),
    path('internal/home-v210-preview/', home_v210.preview, name='home-v210-preview'),
    path('internal/companies/<str:pk>/profile-v210/', profile_v210.preview, name='company-v210-preview'),
    path('internal/companies/<str:pk>/vote-preview-v216/', vote_form_preview, name='vote-v216-preview'),
    path('internal/criteria/', include('criteria_v2.urls')),  # jobiew_dual_framework_v200
    path('admin-map-assets/<path:asset_path>', map_asset, name='admin-map-assets'),
    path('admin-location-reverse/', reverse_address, name='admin-location-reverse-v45'),
    path('',homepage_public_v220.home_or_directory,name='company-index'),
    path('companies/',company_views.index,name='company-directory'),
    path('companies/<str:pk>/',profile_v210.company_detail_or_design,name='company-detail'),
    path('internal/companies/<str:pk>/five-criteria/', dual_legacy_bridge.historical_preview, name='company-five-criteria-private-preview'),
    path('internal/companies/compare-five-criteria/', dual_legacy_bridge.historical_compare, name='company-five-criteria-private-compare'),
    path('internal/companies/analytics-five-criteria/', dual_legacy_bridge.historical_analytics, name='company-five-criteria-private-analytics'),
    path('compare/', compare_companies, name='company-compare'),
    path('evaluation-guide/', company_views.evaluation_guide, name='evaluation-guide'),
    path('how-it-works/', company_views.how_it_works, name='how-it-works'),
    path('map/', company_views.company_map, name='company-map'),
    path('api/companies/<str:pk>/scorecard/', public_scorecard_api, name='public-company-scorecard'),
    path('api/locations.geojson',company_views.approved_geojson,name='verified-company-locations'),
]
