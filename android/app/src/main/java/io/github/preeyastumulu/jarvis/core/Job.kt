package io.github.preeyastumulu.jarvis.core

/** Something you asked for that takes a moment and can be stopped. */
interface Job {
    val isStopped: Boolean

    /** Safe to call from any thread. */
    fun stop(why: String)

    fun run(): Outcome
}

/**
 * A question. Your PC answers it, or the phone's own model when the PC can't be reached. Nothing on
 * the phone is read or pressed for it.
 */
class Question(
    private val text: String,
    private val pc: Pc?,
    private val own: Brain? = null,
    private val onlyPc: Boolean = false,
) : Job {
    @Volatile
    override var isStopped = false
        private set

    override fun stop(why: String) {
        isStopped = true
    }

    override fun run(): Outcome = try {
        Outcome(Outcome.Kind.DONE, answer(), 0)
    } catch (e: BrainError) {
        Outcome(Outcome.Kind.FAILED, e.message ?: "The PC stopped answering.", 0)
    }

    private fun answer(): String {
        val alone = own?.takeIf { !onlyPc }
        if (pc != null && (alone == null || !pc.isAway)) {
            try {
                return pc.ask(text)
            } catch (e: Unreachable) {
                if (alone == null || isStopped) throw e
            }
        }
        val model = alone ?: throw BrainError("That needs your PC. Link it in the Jarvis app.")
        Alone.cannot(text)?.let { throw BrainError(it) }
        return model.reply(Alone.RULES, text).trim().ifEmpty { "I don't know." }
    }
}
