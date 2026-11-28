package `in`.medilink.patient.data.local

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "patient_profile")
data class PatientProfileEntity(
    @PrimaryKey val id: String,
    val name: String,
    val phone: String,
    val abhaId: String?,
    val keycloakSub: String,
)

@Entity(tableName = "active_request_meta")
data class ActiveRequestEntity(
    @PrimaryKey val requestId: String,
    val requestingHospitalName: String,
    val resourceType: String,
    val resourceName: String,
    val quantity: Int,
    val urgency: String,
    val status: String,
    val currentRadiusKm: Double,
    val chosenHospitalId: String?,
)

@Entity(tableName = "accepted_hospitals")
data class AcceptedHospitalEntity(
    @PrimaryKey val responseId: String,
    val requestId: String,
    val hospitalId: String,
    val hospitalName: String,
    val hospitalAddress: String,
    val hospitalContact: String,
    val distanceKm: Double,
    val etaMinutes: Int?,
    val note: String?,
    val respondedAt: String,
    val isChosen: Boolean,
)

@Entity(tableName = "medical_reports")
data class ReportEntity(
    @PrimaryKey val id: String,
    val patientId: String,
    val hospitalId: String,
    val hospitalName: String,
    val fhirResourceType: String,
    val title: String,
    val summary: String,
    val reportDate: String,
    val s3Region: String,
    val sha256Hash: String,
    val contentType: String? = null,
    val originalFilename: String? = null,
    val fileSizeBytes: Int? = null,
)

@Entity(tableName = "patient_consents")
data class ConsentEntity(
    @PrimaryKey val id: String,
    val patientId: String,
    val hospitalId: String,
    val hospitalName: String,
    val requestId: String?,
    val purpose: String,
    val scope: String,
    val status: String,
    val grantedAt: String,
    val expiresAt: String,
    val revokedAt: String?,
)
