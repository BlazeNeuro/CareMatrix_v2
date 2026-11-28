package `in`.medilink.patient.di

import android.content.Context
import androidx.room.Room
import dagger.Binds
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import `in`.medilink.patient.data.local.ActiveRequestDao
import `in`.medilink.patient.data.local.ConsentDao
import `in`.medilink.patient.data.local.MediLinkDatabase
import `in`.medilink.patient.data.local.PatientDao
import `in`.medilink.patient.data.local.ReportDao
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.prefs.PatientSessionState
import `in`.medilink.patient.data.remote.MediLinkApi
import `in`.medilink.patient.data.repository.OfflineFirstPatientRepository
import `in`.medilink.patient.data.repository.PatientRepository
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.util.concurrent.TimeUnit
import javax.inject.Singleton

@Module
@InstallIn(SingletonComponent::class)
object NetworkAndDatabaseModule {

    @Provides
    @Singleton
    fun provideOkHttpClient(preferences: PatientPreferences): OkHttpClient {
        val logging = HttpLoggingInterceptor().apply {
            level = HttpLoggingInterceptor.Level.BASIC
        }
        return OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                val original = chain.request()
                val configuredBase = preferences.state.value.baseUrl.toHttpUrlOrNull()
                val isOidcTokenCall = original.url.encodedPath.endsWith("/protocol/openid-connect/token")
                val builder = if (!isOidcTokenCall && configuredBase != null) {
                    val newUrl = original.url.newBuilder()
                        .scheme(configuredBase.scheme)
                        .host(configuredBase.host)
                        .port(configuredBase.port)
                        .build()
                    original.newBuilder().url(newUrl)
                } else {
                    original.newBuilder()
                }
                val token = preferences.state.value.accessToken
                if (!isOidcTokenCall && !token.isNullOrBlank() && original.header("Authorization") == null) {
                    builder.header("Authorization", "Bearer $token")
                }
                val response = chain.proceed(builder.build())
                val isAuthPath = original.url.encodedPath.endsWith("/patient/auth/login")
                if (response.code == 401 && !isAuthPath && !isOidcTokenCall) {
                    preferences.expireAccessToken()
                }
                response
            }
            .addInterceptor(logging)
            .build()
    }

    @Provides
    @Singleton
    fun provideRetrofit(okHttpClient: OkHttpClient): Retrofit =
        Retrofit.Builder()
            .baseUrl(PatientSessionState.DEFAULT_BASE_URL)
            .client(okHttpClient)
            .addConverterFactory(GsonConverterFactory.create())
            .build()

    @Provides
    @Singleton
    fun provideMediLinkApi(retrofit: Retrofit): MediLinkApi =
        retrofit.create(MediLinkApi::class.java)

    @Provides
    @Singleton
    fun provideDatabase(@ApplicationContext context: Context): MediLinkDatabase =
        Room.databaseBuilder(
            context,
            MediLinkDatabase::class.java,
            "medilink_patient.db",
        ).fallbackToDestructiveMigration(true).build()

    @Provides
    fun providePatientDao(db: MediLinkDatabase): PatientDao = db.patientDao()

    @Provides
    fun provideActiveRequestDao(db: MediLinkDatabase): ActiveRequestDao = db.activeRequestDao()

    @Provides
    fun provideReportDao(db: MediLinkDatabase): ReportDao = db.reportDao()

    @Provides
    fun provideConsentDao(db: MediLinkDatabase): ConsentDao = db.consentDao()
}

@Module
@InstallIn(SingletonComponent::class)
abstract class RepositoryModule {
    @Binds
    @Singleton
    abstract fun bindPatientRepository(
        impl: OfflineFirstPatientRepository,
    ): PatientRepository
}
