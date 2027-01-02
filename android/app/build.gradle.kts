plugins {
    alias(libs.plugins.android)
    alias(libs.plugins.compose)
}

// The release key never lies in the repository, see docs/development.md.
val keystore: String? = System.getenv("ANDROID_KEYSTORE_FILE")

android {
    namespace = "live.botparty.robot"
    compileSdk {
        version = release(37) { minorApiLevel = 2 }
    }

    defaultConfig {
        applicationId = "live.botparty.robot"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
    }

    signingConfigs {
        if (keystore != null) {
            create("release") {
                storeFile = file(keystore)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            ndk { abiFilters += "x86_64" } // for the emulator
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("release")
        }
        // The release build for measuring on the emulator: signed with the debug key.
        create("measure") {
            initWith(getByName("release"))
            matchingFallbacks += "release"
            signingConfig = signingConfigs.getByName("debug")
            ndk { abiFilters += "x86_64" }
        }
    }

    sourceSets.getByName("measure").kotlin.directories += "src/release/java"

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    packaging {
        // Smaller download. The libraries are unpacked once during the installation.
        jniLibs.useLegacyPackaging = true
        resources.excludes += listOf("META-INF/*.version", "META-INF/LICENSE*", "DebugProbesKt.bin", "kotlin/**")
    }

    lint {
        warningsAsErrors = true
        // New versions of libraries must not break a build that was green before.
        disable += listOf("GradleDependency", "NewerVersionAvailable", "AndroidGradlePluginVersion", "OldTargetApi")
        disable += "ChromeOsAbiSupport" // a laptop is no robot
        disable += "ObsoleteSdkInt" // wants the icon in a folder that the build does not read
    }
}

dependencies {
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.foundation)
    implementation(libs.compose.ui)
    implementation(libs.activity.compose)
    implementation(libs.lifecycle.compose)
    implementation(libs.core)
    implementation(libs.coroutines)
    implementation(libs.serialization.json)
    implementation(libs.livekit)
    implementation(libs.okhttp)
    implementation(libs.usb.serial)
    implementation(libs.zxing)

    testImplementation(libs.junit)
    testImplementation(libs.mockwebserver)
}
