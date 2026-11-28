package `in`.medilink.patient.data.local

import androidx.room.Database
import androidx.room.RoomDatabase

@Database(
    entities = [
        PatientProfileEntity::class,
        ActiveRequestEntity::class,
        AcceptedHospitalEntity::class,
        ReportEntity::class,
        ConsentEntity::class,
    ],
    version = 2,
    exportSchema = false,
)
abstract class MediLinkDatabase : RoomDatabase() {
    abstract fun patientDao(): PatientDao
    abstract fun activeRequestDao(): ActiveRequestDao
    abstract fun reportDao(): ReportDao
    abstract fun consentDao(): ConsentDao
}
