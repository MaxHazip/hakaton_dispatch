import { ShieldCheck } from 'lucide-react'

import { CallPanel } from './CallPanel'
import { useVoiceCall } from './useVoiceCall'

export function CallerPage() {
    const voice = useVoiceCall()

    return (
        <main className="voice-caller-page">

            <div className="voice-caller-container">

                <header className="voice-caller-heading">
                    <ShieldCheck size={36} />

                    <h1>Диспетчерская служба</h1>

                    <p>Учебный прототип голосовой связи</p>
                </header>

                <CallPanel
                    role="caller"
                    voice={voice}
                />

                <footer className="voice-disclaimer">
                    Система предназначена исключительно
                    для демонстрации. Не используйте её
                    для реальных экстренных вызовов.
                </footer>

            </div>

        </main>
    )
}