package `in`.medilink.patient.data.remote

import com.google.gson.annotations.SerializedName

data class PatientOtpLoginRequest(
    val phone: String,
    val otp: String,
    val name: String? = null,
    @SerializedName("abha_id") val abhaId: String? = null,
)

data class PatientProfileDto(
    val id: String,
    val uid: String = "",
    val name: String,
    val phone: String,
    @SerializedName("abha_id") val abhaId: String?,
    @SerializedName("keycloak_sub") val keycloakSub: String,
    @SerializedName("access_token") val accessToken: String? = null,
)

data class AcceptedHospitalDto(
    @SerializedName("response_id") val responseId: String,
    @SerializedName("hospital_id") val hospitalId: String,
    @SerializedName("hospital_name") val hospitalName: String,
    @SerializedName("hospital_address") val hospitalAddress: String,
    @SerializedName("hospital_contact") val hospitalContact: String,
    @SerializedName("distance_km") val distanceKm: Double,
    @SerializedName("eta_minutes") val etaMinutes: Int?,
    val note: String?,
    @SerializedName("responded_at") val respondedAt: String,
    @SerializedName("is_chosen") val isChosen: Boolean,
)

data class PatientRequestResponsesDto(
    @SerializedName("request_id") val requestId: String,
    @SerializedName("requesting_hospital_name") val requestingHospitalName: String,
    @SerializedName("resource_type") val resourceType: String,
    @SerializedName("resource_name") val resourceName: String,
    val quantity: Int,
    val urgency: String,
    val status: String,
    @SerializedName("current_radius_km") val currentRadiusKm: Double,
    @SerializedName("chosen_hospital_id") val chosenHospitalId: String?,
    @SerializedName("accepted_hospitals") val acceptedHospitals: List<AcceptedHospitalDto>,
)

data class ChooseHospitalRequest(
    @SerializedName("patient_id") val patientId: String,
    @SerializedName("hospital_id") val hospitalId: String,
)

data class ChooseHospitalResultDto(
    @SerializedName("request_id") val requestId: String,
    @SerializedName("patient_id") val patientId: String,
    @SerializedName("chosen_hospital_id") val chosenHospitalId: String,
    @SerializedName("chosen_hospital_name") val chosenHospitalName: String,
    @SerializedName("consent_id") val consentId: String,
    @SerializedName("chosen_at") val chosenAt: String,
)

data class PatientReportDto(
    val id: String,
    @SerializedName("patient_id") val patientId: String,
    @SerializedName("hospital_id") val hospitalId: String,
    @SerializedName("hospital_name") val hospitalName: String,
    @SerializedName("fhir_resource_type") val fhirResourceType: String,
    val title: String,
    val summary: String,
    @SerializedName("report_date") val reportDate: String,
    @SerializedName("s3_region") val s3Region: String,
    @SerializedName("sha256_hash") val sha256Hash: String,
    @SerializedName("content_type") val contentType: String? = null,
    @SerializedName("original_filename") val originalFilename: String? = null,
    @SerializedName("file_size_bytes") val fileSizeBytes: Int? = null,
)

data class PatientConsentDto(
    val id: String,
    @SerializedName("patient_id") val patientId: String,
    @SerializedName("hospital_id") val hospitalId: String,
    @SerializedName("hospital_name") val hospitalName: String,
    @SerializedName("request_id") val requestId: String?,
    val purpose: String,
    val scope: String,
    val status: String,
    @SerializedName("granted_at") val grantedAt: String,
    @SerializedName("expires_at") val expiresAt: String,
    @SerializedName("revoked_at") val revokedAt: String?,
)

data class PatientLinkRequestDto(
    val id: String,
    @SerializedName("hospital_id") val hospitalId: String,
    @SerializedName("hospital_name") val hospitalName: String,
    @SerializedName("patient_uid") val patientUid: String,
    val status: String,
    @SerializedName("patient_id") val patientId: String?,
    @SerializedName("patient_name") val patientName: String?,
    @SerializedName("consent_id") val consentId: String?,
    @SerializedName("created_at") val createdAt: String,
    @SerializedName("expires_at") val expiresAt: String,
    @SerializedName("responded_at") val respondedAt: String?,
)

data class RespondLinkRequestBody(
    val action: String,
)
