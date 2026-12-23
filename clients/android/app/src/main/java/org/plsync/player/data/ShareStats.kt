package org.plsync.player.data

import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.plsync.core.CoreException
import org.plsync.core.LeechInfo
import org.plsync.core.StatsInfo

/** How much you take from Soulseek and how much you give back, and C-90's strike when it gets out of hand. */
class ShareStats(private val session: Session, private val messages: Messages, private val scope: CoroutineScope) {
    private val _state = MutableStateFlow(Load<StatsInfo>())
    val state: StateFlow<Load<StatsInfo>> = _state.asStateFlow()

    /** C-90 is on strike until this is answered. */
    val strike = MutableStateFlow<LeechInfo?>(null)
    private var strikeShown = false

    fun refresh() {
        if (session.client.value?.hasPlsync() != true) return
        scope.launch {
            _state.update { it.copy(loading = true, error = null) }
            if (_state.value.data == null) session.callOrNull { it.cachedStats() }?.let { old -> _state.update { it.copy(data = old) } }
            try {
                val stats = session.call { it.stats() }
                _state.value = Load(stats)
                stats.leech?.takeUnless { strikeShown }?.let {
                    strikeShown = true
                    strike.value = it
                    session.callOrNull { c -> c.leechSeen() }
                }
            } catch (e: CoreException) {
                Log.w(TAG, "stats: ${e.message}")
                _state.update { it.copy(loading = false, error = e.message ?: "plsync didn't answer.") }
            }
        }
    }

    /** The strike was answered. [silence]: don't bring it up again, on any device. */
    fun answerStrike(silence: Boolean) {
        strike.value = null
        if (silence) scope.launch {
            try {
                session.call { it.leechOff() }
                messages.say("C-90 won't bring it up again.")
            } catch (e: CoreException) {
                messages.say(e.message ?: "plsync didn't answer.")
            }
        }
    }

    fun reset() {
        strikeShown = false
        strike.value = null
        _state.value = Load()
    }
}
