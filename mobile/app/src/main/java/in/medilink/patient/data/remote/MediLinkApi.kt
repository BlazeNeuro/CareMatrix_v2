package `in`.medilink.patient.data.remote

import okhttp3.ResponseBody
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Streaming

interface MediLinkApi {
    @POST("patient/auth/login")
    suspend fun loginWithOtp(@Body body: PatientOtpLoginRequest): PatientProfileDto

    @GET("patient/requests/{id}/responses")
    suspend fun getRequestResponses(@Path("id") requestId: String): PatientRequestResponsesDto

    @POST("patient/requests/{id}/choose")
    suspend fun chooseHospital(
        @Path("id") requestId: String,
        @Body body: ChooseHospitalRequest,
    ): ChooseHospitalResultDto

    @GET("patient/reports")
    suspend fun getReports(@Query("patient_id") patientId: String): List<PatientReportDto>

    @GET("patient/reports/{report_id}")
    suspend fun getReportDetail(
        @Path("report_id") reportId: String,
        @Query("patient_id") patientId: String,
    ): PatientReportDto

    @Streaming
    @GET("patient/reports/{report_id}/file")
    suspend fun downloadReportAttachment(
        @Path("report_id") reportId: String,
        @Query("patient_id") patientId: String,
    ): ResponseBody

    @GET("patient/consents")
    suspend fun getConsents(@Query("patient_id") patientId: String): List<PatientConsentDto>

    @DELETE("patient/consents/{consent_id}")
    suspend fun revokeConsent(
        @Path("consent_id") consentId: String,
        @Query("patient_id") patientId: String,
    ): PatientConsentDto

    @GET("patient/links/pending")
    suspend fun getPendingLinkRequests(
        @Query("patient_id") patientId: String? = null,
    ): List<PatientLinkRequestDto>

    @POST("patient/links/{link_id}/respond")
    suspend fun respondToLinkRequest(
        @Path("link_id") linkId: String,
        @Body body: RespondLinkRequestBody,
    ): PatientLinkRequestDto
}
