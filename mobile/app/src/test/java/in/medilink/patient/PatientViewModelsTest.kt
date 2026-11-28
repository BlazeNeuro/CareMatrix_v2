package `in`.medilink.patient

import android.content.SharedPreferences
import `in`.medilink.patient.data.auth.PkceAuthManager
import `in`.medilink.patient.data.fcm.AlertSignalBus
import `in`.medilink.patient.data.local.AcceptedHospitalEntity
import `in`.medilink.patient.data.local.ActiveRequestEntity
import `in`.medilink.patient.data.local.ConsentEntity
import `in`.medilink.patient.data.local.PatientProfileEntity
import `in`.medilink.patient.data.local.ReportEntity
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.remote.PatientLinkRequestDto
import `in`.medilink.patient.data.repository.PatientLoginResult
import `in`.medilink.patient.data.repository.PatientRepository
import `in`.medilink.patient.ui.auth.LoginViewModel
import `in`.medilink.patient.ui.consents.ConsentViewModel
import `in`.medilink.patient.ui.navigation.LinkRequestsViewModel
import `in`.medilink.patient.ui.reports.ReportsViewModel
import `in`.medilink.patient.ui.request.ActiveRequestViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TestWatcher
import org.junit.runner.Description
import java.lang.reflect.Proxy
import java.security.MessageDigest
import java.util.Base64

@OptIn(ExperimentalCoroutinesApi::class)
class MainDispatcherRule(
    private val dispatcher: TestDispatcher = StandardTestDispatcher(),
) : TestWatcher() {
    override fun starting(description: Description) {
        Dispatchers.setMain(dispatcher)
    }

    override fun finished(description: Description) {
        Dispatchers.resetMain()
    }
}

private class InMemorySharedPreferences : SharedPreferences {
    private val map = mutableMapOf<String, Any?>()

    override fun getAll(): MutableMap<String, *> = map.toMutableMap()
    override fun getString(key: String?, defValue: String?): String? =
        (map[key] as? String) ?: defValue
    override fun getStringSet(key: String?, defValues: MutableSet<String>?): MutableSet<String>? = defValues
    override fun getInt(key: String?, defValue: Int): Int = (map[key] as? Int) ?: defValue
    override fun getLong(key: String?, defValue: Long): Long = (map[key] as? Long) ?: defValue
    override fun getFloat(key: String?, defValue: Float): Float = (map[key] as? Float) ?: defValue
    override fun getBoolean(key: String?, defValue: Boolean): Boolean = (map[key] as? Boolean) ?: defValue
    override fun contains(key: String?): Boolean = map.containsKey(key)
    override fun registerOnSharedPreferenceChangeListener(l: SharedPreferences.OnSharedPreferenceChangeListener?) {}
    override fun unregisterOnSharedPreferenceChangeListener(l: SharedPreferences.OnSharedPreferenceChangeListener?) {}

    override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor {
        override fun putString(key: String?, value: String?) = apply { if (key != null) map[key] = value }
        override fun putStringSet(key: String?, values: MutableSet<String>?) = apply { }
        override fun putInt(key: String?, value: Int) = apply { if (key != null) map[key] = value }
        override fun putLong(key: String?, value: Long) = apply { if (key != null) map[key] = value }
        override fun putFloat(key: String?, value: Float) = apply { if (key != null) map[key] = value }
        override fun putBoolean(key: String?, value: Boolean) = apply { if (key != null) map[key] = value }
        override fun remove(key: String?) = apply { map.remove(key) }
        override fun clear() = apply { map.clear() }
        override fun commit(): Boolean = true
        override fun apply() {}
    }
}

private fun fakePreferences(): PatientPreferences {
    val sharedPrefs = InMemorySharedPreferences()
    return PatientPreferences(sharedPrefs)
}

private class FakePatientRepository : PatientRepository {
    val metaFlow = MutableStateFlow<ActiveRequestEntity?>(null)
    val acceptedFlow = MutableStateFlow<List<AcceptedHospitalEntity>>(emptyList())
    val reportsFlow = MutableStateFlow<List<ReportEntity>>(emptyList())
    val consentsFlow = MutableStateFlow<List<ConsentEntity>>(emptyList())
    val pendingLinks = mutableListOf<PatientLinkRequestDto>()

    var failNetwork: Boolean = false
    var refreshCalls: Int = 0
    var lastRespondedAccept: Boolean? = null

    override suspend fun loginWithOtp(
        phone: String,
        otp: String,
        name: String?,
        abhaId: String?,
    ): Result<PatientLoginResult> {
        if (otp != "123456") {
            return Result.failure(IllegalArgumentException("Invalid OTP"))
        }
        val profile = PatientProfileEntity(
            id = "pat-1",
            name = name ?: "Rohan Verma",
            phone = phone,
            abhaId = abhaId,
            keycloakSub = "kc-pat-1",
        )
        return Result.success(
            PatientLoginResult(
                profile = profile,
                uid = "4829103847",
                accessToken = "pat-jwt-token",
            )
        )
    }

    override fun observeRequestMeta(requestId: String): Flow<ActiveRequestEntity?> = metaFlow
    override fun observeAcceptedHospitals(requestId: String): Flow<List<AcceptedHospitalEntity>> =
        acceptedFlow

    override suspend fun refreshRequestResponses(requestId: String): Result<Unit> {
        refreshCalls += 1
        if (failNetwork) {
            return Result.failure(RuntimeException("Offline"))
        }
        metaFlow.value = ActiveRequestEntity(
            requestId = requestId,
            requestingHospitalName = "AIIMS Delhi",
            resourceType = "medicine",
            resourceName = "Docetaxel 80mg",
            quantity = 2,
            urgency = "critical",
            status = "accepted",
            currentRadiusKm = 10.0,
            chosenHospitalId = metaFlow.value?.chosenHospitalId,
        )
        acceptedFlow.value = listOf(
            AcceptedHospitalEntity(
                responseId = "resp-1",
                requestId = requestId,
                hospitalId = "hosp-2",
                hospitalName = "Safdarjung Hospital",
                hospitalAddress = "Ring Road, Delhi",
                hospitalContact = "+91-11-26707444",
                distanceKm = 0.45,
                etaMinutes = 14,
                note = "Ready at pharmacy",
                respondedAt = "2026-11-28T10:00:00Z",
                isChosen = metaFlow.value?.chosenHospitalId == "hosp-2",
            )
        )
        return Result.success(Unit)
    }

    override suspend fun chooseHospital(
        requestId: String,
        patientId: String,
        hospitalId: String,
    ): Result<String> {
        metaFlow.value = metaFlow.value?.copy(chosenHospitalId = hospitalId)
        acceptedFlow.value = acceptedFlow.value.map {
            it.copy(isChosen = it.hospitalId == hospitalId)
        }
        return Result.success("Safdarjung Hospital")
    }

    override fun observeReports(patientId: String): Flow<List<ReportEntity>> =
        reportsFlow.map { list -> list.filter { it.patientId == patientId } }

    override fun observeReportById(reportId: String): Flow<ReportEntity?> =
        reportsFlow.map { list -> list.firstOrNull { it.id == reportId } }

    override suspend fun refreshReports(patientId: String): Result<Unit> {
        reportsFlow.value = listOf(
            ReportEntity(
                id = "rep-1",
                patientId = patientId,
                hospitalId = "hosp-1",
                hospitalName = "AIIMS Delhi",
                fhirResourceType = "DiagnosticReport",
                title = "Oncology CBC Panel",
                summary = "ANC 1,450/uL",
                reportDate = "2026-11-25T10:00:00Z",
                s3Region = "ap-south-1",
                sha256Hash = "abcd1234",
                contentType = "application/pdf",
                originalFilename = "cbc_panel.pdf",
                fileSizeBytes = 12,
            )
        )
        return Result.success(Unit)
    }

    override suspend fun downloadReportAttachment(
        reportId: String,
        patientId: String,
    ): Result<ByteArray> = Result.success("%PDF-1.4 ok".toByteArray())

    override fun observeConsents(patientId: String): Flow<List<ConsentEntity>> =
        consentsFlow.map { list -> list.filter { it.patientId == patientId } }

    override suspend fun refreshConsents(patientId: String): Result<Unit> {
        consentsFlow.value = listOf(
            ConsentEntity(
                id = "con-1",
                patientId = patientId,
                hospitalId = "hosp-2",
                hospitalName = "Safdarjung Hospital",
                requestId = "req-1",
                purpose = "emergency_care_fulfillment",
                scope = "fhir:DiagnosticReport",
                status = "granted",
                grantedAt = "2026-11-28T10:00:00Z",
                expiresAt = "2026-12-01T10:00:00Z",
                revokedAt = null,
            )
        )
        return Result.success(Unit)
    }

    override suspend fun revokeConsent(consentId: String, patientId: String): Result<Unit> {
        consentsFlow.value = consentsFlow.value.map {
            if (it.id == consentId) it.copy(status = "revoked", revokedAt = "2026-11-28T11:00:00Z") else it
        }
        return Result.success(Unit)
    }

    override suspend fun getPendingLinkRequests(patientId: String): Result<List<PatientLinkRequestDto>> {
        if (failNetwork) return Result.failure(RuntimeException("Offline"))
        return Result.success(pendingLinks.toList())
    }

    override suspend fun respondToLinkRequest(
        linkId: String,
        accept: Boolean,
        patientId: String,
    ): Result<PatientLinkRequestDto> {
        lastRespondedAccept = accept
        val item = pendingLinks.first { it.id == linkId }
        pendingLinks.removeAll { it.id == linkId }
        return Result.success(
            item.copy(
                status = if (accept) "confirmed" else "rejected",
                patientId = patientId,
            )
        )
    }
}

@OptIn(ExperimentalCoroutinesApi::class)
class PatientViewModelsTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    @Test
    fun loginViewModel_savesSessionOnValidOtp() = runTest {
        val prefs = fakePreferences()
        val repo = FakePatientRepository()
        val pkce = PkceAuthManager(OkHttpClient(), prefs)
        val vm = LoginViewModel(repo, prefs, pkce)

        vm.updatePhone("+919810000001")
        vm.updateOtp("123456")
        vm.updateName("Rohan Verma")
        vm.submitLogin()
        advanceUntilIdle()

        assertTrue(vm.uiState.value.signedIn)
        assertEquals("pat-1", prefs.state.value.patientId)
        assertEquals("4829103847", prefs.state.value.patientUid)
        assertEquals("pat-jwt-token", prefs.state.value.accessToken)
    }

    @Test
    fun pkceAuthManager_generatesS256AuthorizeUrl_andExchangesToken() = runTest {
        val prefs = fakePreferences()
        val claimsJson = """{"sub":"kc-1","patient_id":"pat-42","name":"Asha Singh","phone_number":"+919800000042"}"""
        val claimsB64 = Base64.getUrlEncoder().withoutPadding().encodeToString(claimsJson.toByteArray())
        val mockJwt = "header.$claimsB64.sig"

        val mockHttp = OkHttpClient.Builder()
            .addInterceptor { chain ->
                Response.Builder()
                    .request(chain.request())
                    .protocol(Protocol.HTTP_1_1)
                    .code(200)
                    .message("OK")
                    .body("""{"access_token":"$mockJwt","expires_in":900}""".toResponseBody("application/json".toMediaType()))
                    .build()
            }
            .build()

        val pkce = PkceAuthManager(mockHttp, prefs)
        val authUrl = pkce.createAndPersistAuthorizeUrl()
        assertTrue(authUrl.contains("/realms/patients/protocol/openid-connect/auth"))
        assertTrue(authUrl.contains("code_challenge_method=S256"))
        assertTrue(authUrl.contains("patient%2FDiagnosticReport.read"))

        val stateParam = authUrl.substringAfter("state=").substringBefore("&")
        val challengeParam = authUrl.substringAfter("code_challenge=").substringBefore("&")

        val result = pkce.exchangeAuthorizationCode(code = "auth-code-123", returnedState = stateParam)
        assertTrue(result.isSuccess)
        assertEquals(mockJwt, prefs.state.value.accessToken)
        assertEquals("pat-42", prefs.state.value.patientId)

        // Verify SHA-256 helper matches RFC 7636 S256
        val verifier = "sample-verifier-value"
        val expectedChallenge = Base64.getUrlEncoder().withoutPadding().encodeToString(
            MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray())
        )
        assertEquals(expectedChallenge, pkce.computeS256Challenge(verifier))
    }

    @Test
    fun activeRequestViewModel_loadsAcceptances_reactsToFcm_andChoosesHospital() = runTest {
        val prefs = fakePreferences().apply {
            saveSession("pat-1", "Rohan Verma", "+919810000001")
            setPollingSeconds(60)
        }
        val repo = FakePatientRepository()
        val bus = AlertSignalBus()
        val vm = ActiveRequestViewModel(repo, prefs, bus)

        vm.trackRequest("req-1")
        testScheduler.runCurrent()

        assertEquals(1, vm.uiState.value.acceptedHospitals.size)
        assertEquals("Safdarjung Hospital", vm.uiState.value.acceptedHospitals[0].hospitalName)

        // FCM signal triggers immediate refresh
        val beforeCalls = repo.refreshCalls
        bus.emitRequestUpdate("req-1")
        testScheduler.runCurrent()
        assertTrue(repo.refreshCalls > beforeCalls)

        // Patient chooses accepting hospital
        vm.chooseHospital("hosp-2")
        testScheduler.runCurrent()
        assertEquals("Confirmed: Safdarjung Hospital", vm.uiState.value.statusMessage)
        assertTrue(vm.uiState.value.acceptedHospitals[0].isChosen)

        // Offline fallback keeps cached Room data visible
        repo.failNetwork = true
        vm.refreshNow()
        testScheduler.runCurrent()
        assertTrue(vm.uiState.value.isOfflineFallback)
        assertEquals(1, vm.uiState.value.acceptedHospitals.size)
        vm.stopPolling()
    }

    @Test
    fun reportsAndConsentViewModels_loadReadOnlyReports_andRevokeConsent() = runTest {
        val prefs = fakePreferences().apply {
            saveSession("pat-1", "Rohan Verma", "+919810000001")
        }
        val repo = FakePatientRepository()

        val reportsVm = ReportsViewModel(repo, prefs)
        advanceUntilIdle()
        assertEquals(1, reportsVm.uiState.value.reports.size)
        reportsVm.selectReport(reportsVm.uiState.value.reports[0])
        advanceUntilIdle()
        assertNotNull(reportsVm.uiState.value.selectedReport)
        assertNotNull(reportsVm.uiState.value.attachmentBytes)
        assertEquals("rep-1", reportsVm.uiState.value.attachmentReportId)

        val consentVm = ConsentViewModel(repo, prefs)
        advanceUntilIdle()
        assertEquals(1, consentVm.uiState.value.consents.size)
        assertEquals("granted", consentVm.uiState.value.consents[0].status)

        consentVm.revokeConsent("con-1")
        advanceUntilIdle()
        assertEquals("revoked", consentVm.uiState.value.consents[0].status)
        assertFalse(consentVm.uiState.value.consents.isEmpty())
    }

    @Test
    fun linkRequestsViewModel_pollsAndConfirmsHospitalLink() = runTest {
        val prefs = fakePreferences().apply {
            saveSession(
                patientId = "pat-1",
                name = "Rohan Verma",
                phone = "+919810000001",
                patientUid = "4829103847",
                accessToken = "pat-jwt-token",
            )
        }
        val repo = FakePatientRepository().apply {
            pendingLinks.add(
                PatientLinkRequestDto(
                    id = "link-1",
                    hospitalId = "hosp-1",
                    hospitalName = "AIIMS Delhi",
                    patientUid = "4829103847",
                    status = "pending",
                    patientId = "pat-1",
                    patientName = "Rohan Verma",
                    consentId = null,
                    createdAt = "2026-11-28T12:00:00Z",
                    expiresAt = "2026-11-28T12:15:00Z",
                    respondedAt = null,
                )
            )
        }

        val vm = LinkRequestsViewModel(repo, prefs)
        vm.refreshPendingLinks()
        advanceUntilIdle()

        assertNotNull(vm.uiState.value.pendingLink)
        assertEquals("AIIMS Delhi", vm.uiState.value.pendingLink?.hospitalName)

        vm.respond(accept = true)
        advanceUntilIdle()

        assertEquals(true, repo.lastRespondedAccept)
        assertNull(vm.uiState.value.pendingLink)
        assertTrue(vm.uiState.value.statusMessage?.contains("Linked with AIIMS Delhi") == true)
    }
}
