import java.io.FileInputStream
import java.util.Properties

plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

// Cấu hình ký bản release đọc từ keystore.properties (KHÔNG commit). Vắng file này thì
// bản release không được ký — người build từ source tự lo keystore của họ.
val keystorePropsFile = rootProject.file("keystore.properties")
val keystoreProps = Properties().apply {
    if (keystorePropsFile.exists()) FileInputStream(keystorePropsFile).use { load(it) }
}

android {
    namespace = "vn.lch.findertag"
    compileSdk = 36

    defaultConfig {
        applicationId = "vn.lch.findertag"
        minSdk = 26
        targetSdk = 36
        versionCode = 4
        versionName = "1.2"
        ndk { abiFilters += listOf("arm64-v8a") }
    }
    signingConfigs {
        if (keystorePropsFile.exists()) {
            create("release") {
                storeFile = file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (keystorePropsFile.exists()) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
    }
    buildFeatures {
        buildConfig = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // dùng JDK đang cài trên máy (25) thay vì đòi tải JDK 17
}

dependencies {
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.core:core-ktx:1.15.0")
}

chaquopy {
    defaultConfig {
        version = "3.11"
        buildPython("/opt/homebrew/bin/python3.11")
        pip {
            options("--find-links", "$projectDir/../localwheels")
            install("cryptography==42.0.8")
            install("pycryptodomex==3.21.0")
            install("ecdsa")
            install("protobuf==4.25.3")
            install("pyscrypt")
            install("gpsoauth")
            install("requests")
            install("beautifulsoup4")
            install("pytz")
            install("aiohttp")
            install("http_ece==1.2.1")
            install("httpx")
            install("h2")
        }
    }
}
