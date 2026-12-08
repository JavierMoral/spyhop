### Depuración

Cuando un test o el portal no hacen lo que esperas, observa el código en
ejecución antes de cambiarlo. Usa solo el bundle de este worktree:
`CLAUDE.local.md` o las reglas del repositorio dan su ruta y sus puertos.

- **Logs:** lee `<bundle>/logs/liferay.<fecha>.log` y
  `<tomcat>/logs/catalina.out`. Busca la traza completa y su causa.
- **Gogo shell:** `lb <nombre>`, `diag <id>` y `scr:info <componente>` dicen
  por qué un módulo o un componente no está activo. Envía los comandos con
  pausas:
  `(sleep 2; printf 'lb <nombre>\r\n'; sleep 3; printf 'disconnect\r\ny\r\n') | timeout 15 telnet localhost <puerto Gogo>`
- **Depurador:** el bundle arranca con `catalina.sh jpda start` y escucha en
  el puerto JPDA. Usa `$JAVA_HOME/bin/jdb` con los comandos por stdin. Envía
  en paralelo la petición que llega al breakpoint:
  `(printf 'stop at <clase>:<línea>\n'; sleep 10; printf 'where\nlocals\nprint <expresión>\nclear <clase>:<línea>\ncont\n'; sleep 2; printf 'exit\n') | timeout 60 $JAVA_HOME/bin/jdb -attach localhost:<puerto JPDA>`
  Un breakpoint para el hilo de la petición: quita siempre los breakpoints y
  ejecuta `cont` y `exit`. Si otro depurador está conectado, no lo
  desconectes: usa los logs.
- Quita los logs temporales de depuración antes del commit.
