import java.util.Properties
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

// clients/ is the Cargo workspace: plsync-core, the desktop app and android/bridge.
val clientsDir: File = rootProject.projectDir.parentFile
val desktopAssets = File(clientsDir, "desktop/assets")
val genKotlinDir: File = layout.buildDirectory.dir("generated/uniffi").get().asFile
val genResDir: File = layout.buildDirectory.dir("generated/plsyncRes").get().asFile
val jniOutDir: File = layout.buildDirectory.dir("rustJniLibs").get().asFile
val cargo: String = providers.gradleProperty("plsync.cargo").getOrElse("cargo")
val buildNative: Boolean = providers.gradleProperty("plsync.native").getOrElse("true").toBoolean()

// The Rust library as GitHub built it (plsync-bridge.zip), for everyone who doesn't have Rust: README.md.
val prebuilt: File? = File(clientsDir, "android/bridge/prebuilt").takeIf { it.isDirectory }

val hostLib: String = System.getProperty("os.name").lowercase().let {
    when {
        it.contains("win") -> "plsync_bridge.dll"
        it.contains("mac") -> "libplsync_bridge.dylib"
        else -> "libplsync_bridge.so"
    }
}

android {
    namespace = "org.plsync.player"
    compileSdk = 36

    defaultConfig {
        applicationId = "org.plsync.player"
        minSdk = 26
        targetSdk = 36
        versionCode = 3
        versionName = "0.2.1"
    }

    // The release workflow signs with the project's key, kept in GitHub's secrets. Without one a release
    // build gets this computer's debug key, so that it still installs (see README.md).
    val releaseKey = System.getenv("PLSYNC_KEYSTORE")?.let(::File)?.takeIf { it.isFile }
    signingConfigs {
        if (releaseKey != null) create("release") {
            storeFile = releaseKey
            storePassword = System.getenv("PLSYNC_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("PLSYNC_KEY_ALIAS") ?: "plsync"
            keyPassword = System.getenv("PLSYNC_KEY_PASSWORD") ?: System.getenv("PLSYNC_KEYSTORE_PASSWORD")
        }
    }

    buildTypes {
        debug {
            ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        }
        release {
            // For phones. An emulator needs the other library: -Pplsync.abis=x86_64
            ndk { abiFilters += (findProperty("plsync.abis") as String? ?: "arm64-v8a").split(',') }
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.getByName(if (releaseKey != null) "release" else "debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    testOptions { unitTests.isIncludeAndroidResources = true }

    lint { lintConfig = file("lint.xml") }

    sourceSets["main"].apply {
        java.srcDir(prebuilt?.resolve("kotlin") ?: genKotlinDir)
        res.srcDir(genResDir)
        jniLibs.srcDir(prebuilt?.resolve("jniLibs") ?: jniOutDir)
    }
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

// The bridge's records don't change once they arrive, so Compose may skip a row whose song is the same.
composeCompiler { stabilityConfigurationFiles.add(layout.projectDirectory.file("compose-stability.conf")) }

// -- the Rust bridge ----------------------------------------------------------------------------

/** `plsync.ndk.dir` from local.properties (this computer only, not in git). */
val localNdk: String? = rootProject.file("local.properties").takeIf { it.isFile }?.let { f ->
    Properties().apply { f.reader(Charsets.UTF_8).use { load(it) } }.getProperty("plsync.ndk.dir")
}

/**
 * The NDK cargo-ndk builds with: `plsync.ndk.dir` in local.properties, else
 * ANDROID_NDK_HOME, else the newest under the SDK's ndk/ (Android Studio's SDK Tools).
 */
fun ndkHome(): File? {
    listOfNotNull(localNdk, System.getenv("ANDROID_NDK_HOME"))
        .map(::File).firstOrNull { it.isDirectory }?.let { return it }
    return File(android.sdkDirectory, "ndk").listFiles()?.filter { it.isDirectory }?.maxByOrNull { it.name }
}

val bridgeHost by tasks.registering(Exec::class) {
    group = "plsync"
    description = "Builds plsync-bridge for this computer, to read its Kotlin bindings from."
    workingDir = clientsDir
    commandLine(cargo, "build", "-p", "plsync-bridge")
    inputs.dir(File(clientsDir, "android/bridge/src"))
    inputs.dir(File(clientsDir, "core/src"))
    outputs.file(File(clientsDir, "target/debug/$hostLib"))
}

val uniffiBindings by tasks.registering(Exec::class) {
    group = "plsync"
    description = "Writes the Kotlin bindings (org.plsync.core) from the bridge library."
    dependsOn(bridgeHost)
    workingDir = clientsDir
    commandLine(
        cargo, "run", "-q", "-p", "plsync-bridge", "--features", "cli", "--bin", "uniffi-bindgen", "--",
        "generate", "--library", "target/debug/$hostLib", "--language", "kotlin", "--no-format",
        "--out-dir", genKotlinDir.absolutePath,
    )
    inputs.file(File(clientsDir, "target/debug/$hostLib"))
    inputs.file(File(clientsDir, "android/bridge/uniffi.toml"))
    outputs.dir(genKotlinDir)
    doFirst { genKotlinDir.deleteRecursively() }
    // the generated code calls something Android has had only since version 9: see KeepAlive.kt
    doLast {
        genKotlinDir.walk().filter { it.extension == "kt" }.forEach {
            it.writeText(it.readText().replace("java.lang.ref.Reference.reachabilityFence(this)", "keepAlive(this)"))
        }
    }
}

val bridgeAndroid by tasks.registering(Exec::class) {
    group = "plsync"
    description = "Builds libplsync_bridge.so for arm64-v8a and x86_64 (needs the NDK and cargo-ndk)."
    workingDir = clientsDir
    commandLine(
        cargo, "ndk", "-t", "arm64-v8a", "-t", "x86_64", "--platform", "26",
        "-o", jniOutDir.absolutePath, "build", "--release", "-p", "plsync-bridge",
    )
    inputs.dir(File(clientsDir, "android/bridge/src"))
    inputs.dir(File(clientsDir, "core/src"))
    outputs.dir(jniOutDir)
    onlyIf {
        val ndk = ndkHome()
        if (!buildNative) logger.lifecycle("plsync: skipping the Rust library (plsync.native=false)")
        else if (ndk == null) logger.warn("plsync: no Android NDK found: the APK will not start. See clients/android/README.md.")
        buildNative && ndk != null
    }
    doFirst { environment("ANDROID_NDK_HOME", ndkHome()!!.absolutePath) }
}

val bridgeZip by tasks.registering(Zip::class) {
    group = "plsync"
    description = "Packs the Rust library and its Kotlin bindings for developers without Rust."
    dependsOn(uniffiBindings, bridgeAndroid)
    from(genKotlinDir) { into("prebuilt/kotlin") }
    from(jniOutDir) { into("prebuilt/jniLibs") }
    archiveFileName.set("plsync-bridge.zip")
    destinationDirectory.set(layout.buildDirectory.dir("outputs/bridge"))
}

// -- plsync's pixel font, pixel icons and C-90, shared with the desktop app -----------------------

val plsyncRes by tasks.registering(Sync::class) {
    group = "plsync"
    description = "Copies the pixel font, the pixel icons and C-90's sprite sheet from desktop/assets."
    into(genResDir)
    from(File(desktopAssets, "fonts")) {
        include("Silkscreen-Regular.ttf")
        into("font")
        rename { it.lowercase().replace('-', '_') }
    }
    from(File(desktopAssets, "sprites")) {
        include("mascot.png")
        into("drawable-nodpi")
    }
    from(File(desktopAssets, "sprites/icons")) {
        include("*.png")
        into("drawable-nodpi")
        rename { "ic_$it" }
    }
}

tasks.named("preBuild") {
    dependsOn(plsyncRes)
    if (prebuilt == null) dependsOn(uniffiBindings, bridgeAndroid)
}

dependencies {
    implementation(project(":transitions"))

    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.foundation)
    implementation(libs.compose.material3)
    implementation(libs.activity.compose)
    implementation(libs.lifecycle.viewmodel.compose)
    implementation(libs.lifecycle.viewmodel.navigation3)
    implementation(libs.lifecycle.runtime.compose)
    implementation(libs.navigation3.runtime)
    implementation(libs.navigation3.ui)
    implementation(libs.core.ktx)
    implementation(libs.profileinstaller)
    implementation(libs.media3.exoplayer)
    implementation(libs.media3.session)
    implementation(libs.coil.compose)
    implementation(libs.coroutines.android)
    implementation(libs.coroutines.guava)
    implementation(libs.serialization.json)
    // the .aar carries JNA's own native code for each ABI
    implementation("net.java.dev.jna:jna:${libs.versions.jna.get()}@aar")

    testImplementation(libs.junit)
    testImplementation(libs.robolectric)
    testImplementation(libs.coroutines.test)
}
