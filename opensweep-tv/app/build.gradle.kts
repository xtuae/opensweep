plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "org.opensweep.tv"
    compileSdk = 36

    defaultConfig {
        applicationId = "org.opensweep.tv"
        minSdk = 26          // StorageStatsManager + StorageManager.ACTION_MANAGE_STORAGE
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }

    // Two flavors that differ only in one permission:
    //  - "full": F-Droid / sideload build. May request "All files access" so the large-file
    //    scanner can see non-media files on internal storage and USB drives.
    //  - "play": Google Play build. Drops MANAGE_EXTERNAL_STORAGE (Play restricts it) and
    //    scans media files through MediaStore only.
    flavorDimensions += "store"
    productFlavors {
        create("full") {
            dimension = "store"
            buildConfigField("boolean", "ALL_FILES_ACCESS", "true")
        }
        create("play") {
            dimension = "store"
            buildConfigField("boolean", "ALL_FILES_ACCESS", "false")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // Reproducible builds for F-Droid: no VCS info or dependency blobs baked into the APK.
    dependenciesInfo {
        includeInApk = false
        includeInBundle = false
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

// Build with JDK 21 even when Gradle itself runs on a newer JDK: AGP's jlink step fails on very
// new JDKs. The foojay plugin in settings.gradle.kts downloads JDK 21 if none is installed.
java {
    toolchain {
        languageVersion = JavaLanguageVersion.of(21)
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.foundation)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.tv.material)
    implementation(libs.androidx.compose.material.icons)
    implementation(libs.kotlinx.coroutines.android)
    debugImplementation(libs.androidx.compose.ui.tooling)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
}
