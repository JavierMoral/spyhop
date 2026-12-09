{#- The prompt of a turn of a headless agent (`claude -p`). Rendered as a
    single line. turn: "plan" (the plan, before the review of a person),
    "replan" (the changes to the plan that the person asks, in changes),
    "implement" (after the plan is approved), "full"
    (without a plan review), "change" (a change of the person after a
    completed run), "code_review" (a command phase, with command),
    "fix" (the findings of the failed checkpoints in failed), "answer" (the
    answer of the person to the question of the agent, in changes),
    "message" (a message of the person, in changes) or "continue" (after a
    turn that stopped without a valid end, with the problem in changes).
    new_session: the turn starts a new session after the session of the
    agent is gone. planning: a turn of the plan agent, which changes no
    code. minutes: the time that the turn has for its result. -#}
{%- if new_session -%}
Otro agente trabajó antes en {{ issue_key }} en esta rama y su sesión ya no existe: lee CLAUDE-TASK.md, CLAUDE-PLAN.md si existe, CLAUDE-RESULT.md si existe y los commits de la rama.
{% endif -%}
{%- if turn == "plan" -%}
/goal Lee CLAUDE-TASK.md, obtén de JIRA el contexto que indica, analiza el código y escribe CLAUDE-PLAN.md con el enfoque, los ficheros afectados, los tests previstos y los casos similares del código que sigue, según la sección Patterns. No modifiques código: una persona revisa el plan antes de la implementación.
{%- elif turn == "replan" -%}
/goal Cambia CLAUDE-PLAN.md con estos cambios de la persona que revisa el plan: {{ changes }}
No modifiques código.
{%- elif turn == "implement" -%}
/goal Lee CLAUDE-TASK.md, vuelve a leer los comentarios de {{ issue_key }} en JIRA e implementa CLAUDE-PLAN.md hasta tener commits locales limpios y los tests del módulo en verde. Escribe CLAUDE-RESULT.md según CLAUDE-TASK.md.
{%- elif turn == "full" -%}
/goal Lee CLAUDE-TASK.md, obtén de JIRA el contexto que indica, analiza el código, escribe CLAUDE-PLAN.md con el enfoque, los tests previstos y los casos similares del código que sigue, según la sección Patterns, e impleméntalo hasta tener commits locales limpios y los tests del módulo en verde. Escribe CLAUDE-RESULT.md según CLAUDE-TASK.md.
{%- elif turn == "change" -%}
/goal Haz este cambio que pide la persona en {{ issue_key }}: {{ changes }}
Haz commits locales limpios y deja en verde los tests de los módulos que cambies. Reescribe CLAUDE-RESULT.md según CLAUDE-TASK.md.
{%- elif turn == "code_review" -%}
/goal Ejecuta `{{ command }}` sobre los commits de esta rama. Nadie contesta las preguntas del comando en este turno: decide tú con CLAUDE-TASK.md y el código, y termina con status question solo cuando la decisión sea de la persona. Deja las correcciones que haga el comando, y corrige tú cada problema importante que el comando encuentre y no corrija. Vuelve a pasar los tests de los módulos que cambien. Después reescribe CLAUDE-RESULT.md según CLAUDE-TASK.md, con lo que el comando encontró, lo que se corrigió y lo que se descartó, y por qué.
{%- elif turn == "fix" -%}
{% include "fix.md" %}
{%- elif turn == "answer" -%}
La persona responde a tu pregunta: {{ changes }}
Sigue con la tarea con esa respuesta.
{%- elif turn == "message" -%}
La persona te dice: {{ changes }}
Haz lo que te pide y sigue con la tarea.
{%- else -%}
Continúa con la tarea de {{ issue_key }}. Tu turno anterior terminó así: {{ changes }}
Corrige eso y termina el trabajo que quedaba.
{%- endif %}
El worktree es {{ root }}: trabaja solo en él. No hagas push.
{% if minutes -%}
Este turno tiene {{ minutes }} minutos. Si no termina antes, Spyhop lo para.
{% endif -%}
{% if planning -%}
No modifiques código. Termina el turno con la salida estructurada: status done y un resumen del plan cuando CLAUDE-PLAN.md esté escrito; o status question con la pregunta, cuando necesites que una persona decida algo antes de seguir.
{%- else -%}
Termina el turno con la salida estructurada: status done y un resumen cuando el trabajo esté hecho, con los commits hechos y CLAUDE-RESULT.md escrito de nuevo en este turno con el estado final, y en tests cada comando de test que has ejecutado en este turno, con su resultado: en command, el texto exacto de la llamada Bash, sin notas; las notas van en result; o status question con la pregunta, cuando necesites que una persona decida algo antes de seguir.
{%- endif %}
