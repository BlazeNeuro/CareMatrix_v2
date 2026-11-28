package `in`.medilink.patient.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow

@Dao
interface PatientDao {
    @Query("SELECT * FROM patient_profile LIMIT 1")
    fun observeProfile(): Flow<PatientProfileEntity?>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertProfile(profile: PatientProfileEntity)

    @Query("DELETE FROM patient_profile")
    suspend fun clearProfile()
}

@Dao
interface ActiveRequestDao {
    @Query("SELECT * FROM active_request_meta WHERE requestId = :requestId LIMIT 1")
    fun observeRequestMeta(requestId: String): Flow<ActiveRequestEntity?>

    @Query("SELECT * FROM accepted_hospitals WHERE requestId = :requestId ORDER BY etaMinutes ASC")
    fun observeAcceptedHospitals(requestId: String): Flow<List<AcceptedHospitalEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertRequestMeta(meta: ActiveRequestEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAcceptedHospitals(items: List<AcceptedHospitalEntity>)

    @Query("DELETE FROM accepted_hospitals WHERE requestId = :requestId")
    suspend fun deleteAcceptedForRequest(requestId: String)
}

@Dao
interface ReportDao {
    @Query("SELECT * FROM medical_reports WHERE patientId = :patientId ORDER BY reportDate DESC")
    fun observeReports(patientId: String): Flow<List<ReportEntity>>

    @Query("SELECT * FROM medical_reports WHERE id = :reportId LIMIT 1")
    fun observeReportById(reportId: String): Flow<ReportEntity?>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertReports(items: List<ReportEntity>)
}

@Dao
interface ConsentDao {
    @Query("SELECT * FROM patient_consents WHERE patientId = :patientId ORDER BY grantedAt DESC")
    fun observeConsents(patientId: String): Flow<List<ConsentEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertConsents(items: List<ConsentEntity>)
}
