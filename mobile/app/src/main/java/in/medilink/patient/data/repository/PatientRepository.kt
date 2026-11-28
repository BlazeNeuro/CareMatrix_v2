package `in`.medilink.patient.data.repository

import `in`.medilink.patient.data.local.AcceptedHospitalEntity
import `in`.medilink.patient.data.local.ActiveRequestDao
import `in`.medilink.patient.data.local.ActiveRequestEntity
import `in`.medilink.patient.data.local.ConsentDao
import `in`.medilink.patient.data.local.ConsentEntity
import `in`.medilink.patient.data.local.PatientDao
import `in`.medilink.patient.data.local.PatientProfileEntity
import `in`.medilink.patient.data.local.ReportDao
import `in`.medilink.patient.data.local.ReportEntity
import `in`.medilink.patient.data.remote.ChooseHospitalRequest
import `in`.medilink.patient.data.remote.MediLinkApi
import `in`.medilink.patient.data.remote.PatientLinkRequestDto
import `in`.medilink.patient.data.remote.PatientOtpLoginRequest
import `in`.medilink.patient.data.remote.RespondLinkRequestBody
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.withContext
import javax.inject.Inject
import javax.inject.Singleton

data class PatientLoginResult(
    val profile: PatientProfileEntity,
    val uid: String,
    val accessToken: String?,
)

data class ActiveRequestSnapshot(
    val meta: ActiveRequestEntity?,
    val acceptedHospitals: List<AcceptedHospitalEntity>,
)

interface PatientRepository {
    suspend fun loginWithOtp(
        phone: String,
        otp: String,
        name: String?,
        abhaId: String?,
    ): Result<PatientLoginResult>

    fun observeRequestMeta(requestId: String): Flow<ActiveRequestEntity?>
    fun observeAcceptedHospitals(requestId: String): Flow<List<AcceptedHospitalEntity>>
    suspend fun refreshRequestResponses(requestId: String): Result<Unit>
    suspend fun chooseHospital(
        requestId: String,
        patientId: String,
        hospitalId: String,
    ): Result<String>

    fun observeReports(patientId: String): Flow<List<ReportEntity>>
    fun observeReportById(reportId: String): Flow<ReportEntity?>
    suspend fun refreshReports(patientId: String): Result<Unit>
    suspend fun downloadReportAttachment(reportId: String, patientId: String): Result<ByteArray>

    fun observeConsents(patientId: String): Flow<List<ConsentEntity>>
    suspend fun refreshConsents(patientId: String): Result<Unit>
    suspend fun revokeConsent(consentId: String, patientId: String): Result<Unit>

    suspend fun getPendingLinkRequests(patientId: String): Result<List<PatientLinkRequestDto>>
    suspend fun respondToLinkRequest(
        linkId: String,
        accept: Boolean,
        patientId: String,
    ): Result<PatientLinkRequestDto>
}

@Singleton
class OfflineFirstPatientRepository @Inject constructor(
    private val api: MediLinkApi,
    private val patientDao: PatientDao,
    private val activeRequestDao: ActiveRequestDao,
    private val reportDao: ReportDao,
    private val consentDao: ConsentDao,
) : PatientRepository {

    override suspend fun loginWithOtp(
        phone: String,
        otp: String,
        name: String?,
        abhaId: String?,
    ): Result<PatientLoginResult> = runCatching {
        val dto = api.loginWithOtp(
            PatientOtpLoginRequest(
                phone = phone.trim(),
                otp = otp.trim(),
                name = name?.trim()?.ifBlank { null },
                abhaId = abhaId?.trim()?.ifBlank { null },
            )
        )
        val entity = PatientProfileEntity(
            id = dto.id,
            name = dto.name,
            phone = dto.phone,
            abhaId = dto.abhaId,
            keycloakSub = dto.keycloakSub,
        )
        patientDao.upsertProfile(entity)
        PatientLoginResult(
            profile = entity,
            uid = dto.uid,
            accessToken = dto.accessToken,
        )
    }

    override fun observeRequestMeta(requestId: String): Flow<ActiveRequestEntity?> =
        activeRequestDao.observeRequestMeta(requestId)

    override fun observeAcceptedHospitals(requestId: String): Flow<List<AcceptedHospitalEntity>> =
        activeRequestDao.observeAcceptedHospitals(requestId)

    override suspend fun refreshRequestResponses(requestId: String): Result<Unit> = runCatching {
        val dto = api.getRequestResponses(requestId)
        val meta = ActiveRequestEntity(
            requestId = dto.requestId,
            requestingHospitalName = dto.requestingHospitalName,
            resourceType = dto.resourceType,
            resourceName = dto.resourceName,
            quantity = dto.quantity,
            urgency = dto.urgency,
            status = dto.status,
            currentRadiusKm = dto.currentRadiusKm,
            chosenHospitalId = dto.chosenHospitalId,
        )
        val accepted = dto.acceptedHospitals.map {
            AcceptedHospitalEntity(
                responseId = it.responseId,
                requestId = dto.requestId,
                hospitalId = it.hospitalId,
                hospitalName = it.hospitalName,
                hospitalAddress = it.hospitalAddress,
                hospitalContact = it.hospitalContact,
                distanceKm = it.distanceKm,
                etaMinutes = it.etaMinutes,
                note = it.note,
                respondedAt = it.respondedAt,
                isChosen = it.isChosen,
            )
        }
        activeRequestDao.upsertRequestMeta(meta)
        activeRequestDao.deleteAcceptedForRequest(dto.requestId)
        if (accepted.isNotEmpty()) {
            activeRequestDao.upsertAcceptedHospitals(accepted)
        }
    }

    override suspend fun chooseHospital(
        requestId: String,
        patientId: String,
        hospitalId: String,
    ): Result<String> = runCatching {
        val result = api.chooseHospital(
            requestId = requestId,
            body = ChooseHospitalRequest(patientId = patientId, hospitalId = hospitalId),
        )
        refreshRequestResponses(requestId)
        refreshConsents(patientId)
        result.chosenHospitalName
    }

    override fun observeReports(patientId: String): Flow<List<ReportEntity>> =
        reportDao.observeReports(patientId)

    override fun observeReportById(reportId: String): Flow<ReportEntity?> =
        reportDao.observeReportById(reportId)

    override suspend fun refreshReports(patientId: String): Result<Unit> = runCatching {
        val dtos = api.getReports(patientId)
        val entities = dtos.map {
            ReportEntity(
                id = it.id,
                patientId = it.patientId,
                hospitalId = it.hospitalId,
                hospitalName = it.hospitalName,
                fhirResourceType = it.fhirResourceType,
                title = it.title,
                summary = it.summary,
                reportDate = it.reportDate,
                s3Region = it.s3Region,
                sha256Hash = it.sha256Hash,
                contentType = it.contentType,
                originalFilename = it.originalFilename,
                fileSizeBytes = it.fileSizeBytes,
            )
        }
        reportDao.upsertReports(entities)
    }

    override suspend fun downloadReportAttachment(
        reportId: String,
        patientId: String,
    ): Result<ByteArray> = runCatching {
        withContext(Dispatchers.IO) {
            api.downloadReportAttachment(reportId = reportId, patientId = patientId).use { body ->
                body.bytes()
            }
        }
    }

    override fun observeConsents(patientId: String): Flow<List<ConsentEntity>> =
        consentDao.observeConsents(patientId)

    override suspend fun refreshConsents(patientId: String): Result<Unit> = runCatching {
        val dtos = api.getConsents(patientId)
        val entities = dtos.map {
            ConsentEntity(
                id = it.id,
                patientId = it.patientId,
                hospitalId = it.hospitalId,
                hospitalName = it.hospitalName,
                requestId = it.requestId,
                purpose = it.purpose,
                scope = it.scope,
                status = it.status,
                grantedAt = it.grantedAt,
                expiresAt = it.expiresAt,
                revokedAt = it.revokedAt,
            )
        }
        consentDao.upsertConsents(entities)
    }

    override suspend fun revokeConsent(consentId: String, patientId: String): Result<Unit> =
        runCatching {
            val dto = api.revokeConsent(consentId = consentId, patientId = patientId)
            consentDao.upsertConsents(
                listOf(
                    ConsentEntity(
                        id = dto.id,
                        patientId = dto.patientId,
                        hospitalId = dto.hospitalId,
                        hospitalName = dto.hospitalName,
                        requestId = dto.requestId,
                        purpose = dto.purpose,
                        scope = dto.scope,
                        status = dto.status,
                        grantedAt = dto.grantedAt,
                        expiresAt = dto.expiresAt,
                        revokedAt = dto.revokedAt,
                    )
                )
            )
        }

    override suspend fun getPendingLinkRequests(patientId: String): Result<List<PatientLinkRequestDto>> =
        runCatching {
            api.getPendingLinkRequests(patientId = patientId)
        }

    override suspend fun respondToLinkRequest(
        linkId: String,
        accept: Boolean,
        patientId: String,
    ): Result<PatientLinkRequestDto> = runCatching {
        val dto = api.respondToLinkRequest(
            linkId = linkId,
            body = RespondLinkRequestBody(action = if (accept) "confirm" else "reject"),
        )
        if (accept) {
            runCatching { refreshConsents(patientId) }
            runCatching { refreshReports(patientId) }
        }
        dto
    }
}
