package live.botparty.robot.control

import kotlinx.coroutines.channels.Channel
import live.botparty.robot.net.ControlCommand

class Waiting(
    val command: ControlCommand,
    val receivedAt: Long,
    /** Drive commands are numbered; null marks everything else (lights, horn, sliders). */
    val motion: Long? = null,
)

/** Waiting commands. Only the newest drive command is kept. Used on one thread. */
class CommandQueue(private val capacity: Int) {
    private val pending = ArrayDeque<Waiting>()
    private val available = Channel<Unit>(Channel.CONFLATED)

    class Offer(val accepted: Boolean, val replaced: List<Waiting>)

    fun offer(item: Waiting): Offer {
        val replaced = if (item.motion != null) cancelMotion() else emptyList()
        if (pending.size >= capacity) return Offer(false, replaced)
        pending.addLast(item)
        available.trySend(Unit)
        return Offer(true, replaced)
    }

    fun cancelMotion(): List<Waiting> {
        val cancelled = pending.filter { it.motion != null }
        pending.removeAll { it.motion != null }
        return cancelled
    }

    suspend fun take(): Waiting {
        while (true) {
            pending.removeFirstOrNull()?.let { return it }
            available.receive()
        }
    }
}
