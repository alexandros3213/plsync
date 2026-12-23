package org.plsync.core

import android.os.Build
import java.lang.ref.Reference

/**
 * Keeps an object of the Rust bindings from being cleaned up while Rust still reads it. The generated code calls
 * `Reference.reachabilityFence` for this, which Android has had only since version 9; the build puts this in its
 * place (see `uniffiBindings` in app/build.gradle.kts).
 */
internal fun keepAlive(it: Any) {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) Reference.reachabilityFence(it) else synchronized(it) {}
}
