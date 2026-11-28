"""Top-level API router wiring."""

from fastapi import APIRouter

from app.api.abdm import router as abdm_router
from app.api.developer import router as developer_router
from app.api.dpdp import router as dpdp_router
from app.api.fhir import router as fhir_router
from app.api.health import router as health_router
from app.api.hospitals import router as hospitals_router
from app.api.oauth import router as oauth_router
from app.api.patient import router as patient_router
from app.api.reports import router as reports_router
from app.api.requests import router as requests_router
from app.api.verify import router as verify_router
from app.api.ws import router as ws_router

root_router = APIRouter()
root_router.include_router(health_router)
root_router.include_router(ws_router)
root_router.include_router(oauth_router, prefix="/oauth", tags=["oauth"])
root_router.include_router(requests_router, prefix="/requests", include_in_schema=False)
root_router.include_router(patient_router, prefix="/patient", include_in_schema=False)
root_router.include_router(fhir_router, prefix="/fhir", include_in_schema=False)
root_router.include_router(reports_router, prefix="/reports", include_in_schema=False)
root_router.include_router(verify_router, prefix="/verify", include_in_schema=False)
root_router.include_router(abdm_router, prefix="/abdm", include_in_schema=False)
root_router.include_router(dpdp_router, prefix="/dpdp", include_in_schema=False)

api_v1_router = APIRouter()
api_v1_router.include_router(hospitals_router, prefix="/hospitals", tags=["hospitals"])
api_v1_router.include_router(requests_router, prefix="/requests", tags=["requests"])
api_v1_router.include_router(patient_router, prefix="/patient", tags=["patient"])
api_v1_router.include_router(developer_router, prefix="/developer", tags=["developer"])
api_v1_router.include_router(fhir_router, prefix="/fhir", tags=["fhir"])
api_v1_router.include_router(reports_router, prefix="/reports", tags=["reports"])
api_v1_router.include_router(verify_router, prefix="/verify", tags=["verify"])
api_v1_router.include_router(abdm_router, prefix="/abdm", tags=["abdm"])
api_v1_router.include_router(dpdp_router, prefix="/dpdp", tags=["dpdp"])
