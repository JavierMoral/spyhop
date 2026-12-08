### Tests: rojo antes que verde

Un test que nunca has visto fallar solo prueba que se ejecuta.

- **Tests unitarios:** escribe el test antes del código de producción. Míralo
  fallar por el motivo que indica el criterio. Después implementa hasta que pase.
- **Tests de integración:** ejecútalos antes de desplegar tus cambios. El bundle
  todavía tiene el código antiguo y los tests ya son los nuevos. Clasifica cada
  test nuevo:
  - Falla en su aserción: es el rojo bueno. Anota la aserción.
  - Falla por un símbolo que no existe, un 404 o un error de compilación: es un
    rojo aceptable. Anota el símbolo.
  - Pasa: es un hallazgo, no un éxito. El test no prueba el criterio. Corrígelo
    antes de seguir.
- Si un test existente falla en esa ejecución, es una regresión que ya existía.
  Investígala antes de seguir.
- Cuando el cambio solo mantiene el comportamiento, no hay rojo. Entonces los
  tests existentes deben pasar antes y después del cambio.

### Cómo verificar los tests

- Ejecuta clases de test y módulos completos. Usa `--tests` con un solo método
  solo para depurar un fallo, nunca para la verificación final.
- No leas el resultado del código de salida. `testIntegration` se ejecuta con
  `ignoreFailures`, así que `BUILD SUCCESSFUL` y `rc=0` no prueban nada. Busca
  `> .* FAILED$` en el log y lee `failures` y `errors` en
  `test-results/integration/TEST-*.xml`.
- No pases la salida de Gradle por `tail`, porque oculta el estado del build.
- Si un test falla justo después de desplegar, ejecútalo otra vez antes de
  investigar. Suele ser un estado antiguo del runtime, no un defecto.
- Cada test que falló en rojo debe pasar ahora. Un test en rojo en las dos
  ejecuciones es un fallo real: investígalo y no lo des por esperado.
- No digas que la tarea está terminada con tests en rojo o sin ejecutar. Si una
  suite no se puede ejecutar, nómbrala y explica por qué.
- En CLAUDE-RESULT.md, indica para cada test nuevo cómo falló antes del cambio
  y que pasa después. Copia los números de los ficheros de resultados.
