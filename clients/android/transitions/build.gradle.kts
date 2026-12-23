import org.jetbrains.kotlin.gradle.dsl.JvmTarget

// How one song turns into the next. Plain Kotlin without Android or Media3, so all of it can be tested on any
// computer in seconds. The app connects it to the player in playback/TransitionAudioSink.kt.
plugins {
    alias(libs.plugins.kotlin.jvm)
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
        // phones don't have the newest Java methods: don't even offer them here
        freeCompilerArgs.add("-Xjdk-release=17")
    }
}

dependencies {
    testImplementation(libs.junit)
}

tasks.test {
    maxHeapSize = "768m"
    testLogging { events("failed", "skipped") }
}

tasks.register<JavaExec>("mixSongs") {
    group = "plsync"
    description = "Joins WAV files the way the app does: -Psongs=\"a.wav;b.wav\" -Pout=mix.wav [-Pmode=smart|fade|off] [-Pfade=6]"
    mainClass = "org.plsync.transitions.tools.MixSongsKt"
    classpath = sourceSets.test.get().runtimeClasspath
    maxHeapSize = "768m"
    workingDir = rootDir
    for (option in listOf("songs", "out", "mode", "fade")) {
        providers.gradleProperty(option).orNull?.let { systemProperty(option, it) }
    }
}
