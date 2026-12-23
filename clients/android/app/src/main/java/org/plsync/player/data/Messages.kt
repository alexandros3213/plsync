package org.plsync.player.data

import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow

/** A short sentence at the bottom of the screen, with one thing to do about it if there is one. */
class Message(val text: String, val action: String? = null, val onAction: () -> Unit = {})

/** Anything can say something; the app's frame (ui/AppShell.kt) shows it. */
class Messages {
    private val _all = MutableSharedFlow<Message>(extraBufferCapacity = 8, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    val all: SharedFlow<Message> = _all.asSharedFlow()

    fun say(text: String) {
        _all.tryEmit(Message(text))
    }

    fun say(text: String, action: String, onAction: () -> Unit) {
        _all.tryEmit(Message(text, action, onAction))
    }
}
