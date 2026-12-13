LOGICFLOW - MOTOR DE INFERENCIA EXTENDIDO
========================================
nArchivo: logicflow_extendido.py

EJECUTAR DESDE VISUAL STUDIO CODE
1. Abre la carpeta que contiene Motor_de_inferencia_extendido.py.
2. Verifica que Python esté instalado y seleccionado como intérprete.
3. En la terminal ejecuta:
   py Motor_de_inferencia_extendido.py 

VOZ (OPCIONAL)
Instala con:
   py -m pip install SpeechRecognition PyAudio pyttsx3

- Micrófono: reconocimiento de voz de Google en español de México (requiere Internet).
- Lectura de respuestas: pyttsx3 utiliza las voces del sistema (normalmente sin Internet).
- Si PyAudio no se instala, comprueba que tu versión de Python y tus controladores
  de audio son compatibles.

CASO DE PRUEBA
Pega las siguientes líneas en la pestaña Base de conocimiento:
Si es de día, entonces voy a trabajar
Si llueve, entonces no voy a trabajar
Es de día

Selecciona Agregar reglas. Luego:
- Pestaña Árbol semántico > Analizar árbol: 2 cerradas, 1 abierta.
- Pestaña Hacia adelante > Ejecutar encadenamiento: p (hecho R3), q (R1).
- Pestaña Hacia atrás: meta 'voy a trabajar': demostrada usando R1 y R3.

GUARDADO
El programa guarda las reglas automáticamente en:
   Descargas/LogicFlow_base_conocimiento.json
Se recuperan al abrir el programa. El botón Borrar todo también actualiza el archivo.

ALCANCE
- Tableaux comprueba satisfacibilidad de fórmulas con y, o, no,
  si...entonces, y si y solo si.
- Ambos encadenamientos usan reglas de Horn: Si A y B, entonces C,
  donde A, B y C son proposiciones simples o sus negaciones.
- Las reglas con 'o', bicondicionales u otras expresiones complejas
  siguen disponibles para tableaux, pero se notifican como omitidas
  por el motor de encadenamiento.
- El reconocimiento de lenguaje natural es limitado; revisa siempre
  la tabla de átomos y las fórmulas antes de ejecutar.
- 'No se pudo demostrar' no significa que la meta sea falsa.