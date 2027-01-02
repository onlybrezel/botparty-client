pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode = RepositoriesMode.FAIL_ON_PROJECT_REPOS
    repositories {
        google()
        mavenCentral()
        exclusiveContent {
            forRepository { maven("https://jitpack.io") }
            filter {
                includeModule("com.github.mik3y", "usb-serial-for-android")
                includeModule("com.github.davidliu", "audioswitch") // needed by LiveKit
            }
        }
    }
}

rootProject.name = "botparty-robot"
include(":app")
