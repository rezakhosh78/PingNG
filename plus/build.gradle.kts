plugins {
    alias(libs.plugins.android.library)
    id("com.chaquo.python") version "17.2.0"
}
android {
    namespace = "com.v2ray.ang.plus"
    compileSdk = 37
    defaultConfig {
        minSdk = 24
        ndk { abiFilters += listOf("arm64-v8a","armeabi-v7a","x86","x86_64") }
    }
}
chaquopy {
    defaultConfig { version = "3.11" }
}
