buildscript {
    dependencies {
        // The Kotlin inside the Android plugin, in the version of the Compose plugin below.
        classpath("org.jetbrains.kotlin:kotlin-gradle-plugin:${libs.versions.kotlin.get()}")
    }
}

plugins {
    alias(libs.plugins.android) apply false
    alias(libs.plugins.compose) apply false
}
