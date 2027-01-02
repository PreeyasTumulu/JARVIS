import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "io.github.preeyastumulu.jarvis"
    compileSdk = 36

    defaultConfig {
        applicationId = "io.github.preeyastumulu.jarvis"
        minSdk = 26
        targetSdk = 36
        versionCode = 8
        versionName = "2.4.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // The project's own key, from the release workflow. Nobody else has it, and nothing else needs it.
    val keyFile = System.getenv("ANDROID_KEY_FILE")
    if (keyFile != null) {
        signingConfigs.create("release") {
            storeFile = file(keyFile)
            storeType = "pkcs12"
            storePassword = System.getenv("ANDROID_KEY_PASSWORD")
            keyAlias = "jarvis"
            keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
        }
        buildTypes.getByName("release").signingConfig = signingConfigs.getByName("release")
    }

    lint {
        abortOnError = false // the report is uploaded by CI; read it before a release
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

// The app needs Android, Kotlin's standard library, a reader for QR codes, and what runs its own model.
dependencies {
    implementation("com.google.zxing:core:3.5.3")
    implementation("com.google.ai.edge.litertlm:litertlm-android:0.21.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303") // Android's own copy is only a stub in unit tests
    androidTestImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.6.2") // on a phone: see .github/workflows/android.yml
}
