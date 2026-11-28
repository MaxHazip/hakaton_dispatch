import { ShieldCheck } from 'lucide-react'

import { CallPanel } from './CallPanel'

export function CallerPage() {
    return (
        <main className="voice-caller-page">

            <div className="voice-caller-container">

                <header className="voice-caller-heading">
                    <ShieldCheck size={36} />

                    <h1>Диспетчерская служба</h1>

                    <p>Учебный прототип голосовой связи</p>
                </header>

                <CallPanel role="caller" />

                <footer className="voice-disclaimer">
                    Система предназначена исключительно
                    для демонстрации. Не используйте её
                    для реальных экстренных вызовов.
                </footer>

            </div>

        </main>
    )
}