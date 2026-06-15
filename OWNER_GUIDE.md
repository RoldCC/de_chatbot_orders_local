# Guía del dueño — Imprex

**Para quién es esta guía:** Para el dueño del negocio. No se necesita conocimiento técnico.  
**Idioma del sistema:** Español (Costa Rica).  
**Soporte técnico:** Contacte al desarrollador si algo no funciona como se describe aquí.

---

## ¿Qué hace el sistema?

El sistema atiende a los clientes automáticamente por Telegram. Cuando un cliente le escribe al bot:

1. El bot le pregunta nombre, correo y otros datos necesarios (con consentimiento explícito, como exige la ley).
2. El bot le ayuda a escoger el material y las especificaciones del trabajo.
3. El bot genera una cotización y, si el cliente acepta, crea la orden automáticamente.
4. Usted recibe una notificación por Telegram cuando llega una orden nueva.
5. Usted avanza el estado de la orden desde el panel de administración.

Lo que **no** hace el bot:
- Recibir pagos (el cobro es contra entrega, entre usted y el cliente).
- Convertir archivos de diseño (STL, CAD). Si el cliente los manda, el bot le avisa a usted.
- Tomar decisiones fuera de su alcance. Si algo es raro o complejo, le avisa a usted.

---

## Cómo iniciar el sistema

La primera vez, o después de un reinicio del servidor, abra una terminal y ejecute:

```
docker compose up -d
```

Eso es todo. El sistema arranca solo. Si no tiene acceso directo al servidor, pídale al técnico que lo haga.

Para verificar que todo esté corriendo, visite el panel de administración (ver sección siguiente).

---

## Panel de administración

**Dirección:** `http://su-servidor/admin` (o la URL que el técnico le configuró).

**Contraseña:** La que está definida en la configuración inicial. Si la olvidó, consulte al técnico.

El panel tiene cuatro secciones en el menú lateral:

| Sección | Para qué sirve |
|---------|---------------|
| Órdenes | Ver y avanzar el estado de los trabajos |
| Materiales | Ver el inventario y actualizar el stock |
| Clientes | Ver los clientes registrados |
| Chat operaciones | Gestionar stock y órdenes por mensaje de texto |

---

## Sección: Órdenes

### Estados de una orden

Cada orden pasa por los siguientes estados en orden:

```
Pendiente → Confirmada → En impresión → Lista → Entregada
```

- **Pendiente:** el cliente creó la orden pero aún no ha sido confirmada.
- **Confirmada:** la orden está en cola para imprimir.
- **En impresión:** ya se está produciendo.
- **Lista:** terminada y esperando al cliente.
- **Entregada:** el cliente la recogió (usted la marca cuando ocurre).

También existen dos estados de excepción:
- **Cancelada:** el cliente canceló antes de entrar a impresión.
- **En espera:** faltó material a mitad del proceso.

### Rutina diaria

1. Abra el panel → **Órdenes**.
2. Filtre por "Confirmada" para ver qué hay en cola.
3. Cuando empiece a imprimir un trabajo, cámbielo a **En impresión**.
4. Cuando termine, cámbielo a **Lista**.
5. Cuando el cliente pase a recoger y pague, cámbielo a **Entregada**.

Cada cambio de estado queda registrado automáticamente con hora y fecha en el historial de auditoría. No puede borrar ese historial.

---

## Sección: Materiales

Aquí ve todo el catálogo de materiales con el stock actual.

### Cómo actualizar el stock después de un pedido de filamento

1. Abra el panel → **Materiales**.
2. Busque el material que recibió.
3. Ingrese la nueva cantidad y guarde.

Si el stock baja del límite configurado (por defecto 5 unidades), el sistema le enviará una alerta por Telegram automáticamente.

Si el stock llega a cero, el bot deja de ofrecer ese material a nuevos clientes hasta que usted actualice el stock.

---

## Sección: Clientes

Esta sección muestra la lista de clientes registrados. Por protección de datos, **los datos personales no se muestran por defecto**.

Para ver los datos de un cliente específico (nombre, correo, teléfono, dirección):

1. Encuentre al cliente en la lista.
2. Haga clic en **Ver datos**.
3. Los datos se descifran y muestran solo para esa consulta.

### Derecho al olvido (Ley 8968)

Si un cliente le pide que borre sus datos personales, usted tiene la obligación legal de hacerlo. Para cumplir:

1. Abra **Clientes**, encuentre al cliente.
2. Haga clic en **Eliminar datos**.
3. El sistema borra todos sus datos personales inmediatamente. Las órdenes del cliente se conservan para contabilidad, pero sin información personal adjunta.

Esta acción **no se puede deshacer**. El historial de cambios de datos del cliente también queda anonimizado.

---

## Chat de operaciones

El Chat de operaciones es un asistente que le permite gestionar el negocio con texto natural, sin tener que buscar en menús.

**Ejemplos de lo que puede escribir:**

- *"Llegaron 10 rollos de PLA blanco"* → el sistema le confirma el stock actual y le pregunta si quiere actualizar.
- *"¿Cuántas órdenes están en impresión?"* → le muestra la lista.
- *"La orden IMP-2026-0042 está lista"* → le muestra el estado actual y le pregunta si confirma el cambio.
- *"¿Qué materiales tienen stock bajo?"* → le muestra los materiales por debajo del límite.

### Reglas importantes del chat

- **Siempre confirme antes de ejecutar.** El asistente le muestra el valor actual y el nuevo valor antes de guardar. Responda "sí" para confirmar o "no" para cancelar.
- **Para cancelar una orden**, el asistente le pedirá confirmación explícita porque la acción no se puede revertir fácilmente.
- El chat **no muestra datos personales** de los clientes. Solo trabaja con referencias de órdenes (ejemplo: IMP-2026-0042) y nombres de materiales.

---

## Alertas por Telegram

El sistema le envía alertas al canal de Telegram del negocio en los siguientes casos:

| Alerta | Qué significa | Qué hacer |
|--------|--------------|-----------|
| 🔔 Orden nueva confirmada | Un cliente acaba de confirmar una orden | Revísela en el panel → Órdenes |
| 🔴 Material agotado | Un material llegó a cero unidades | Pida más filamento y actualice el stock |
| 🟡 Stock bajo | Un material bajó del límite mínimo | Considere hacer un pedido pronto |
| ⚠️ Escalación del bot | El bot encontró algo que no puede resolver solo | Ver sección "Escalaciones" abajo |
| 🔴 Servicio caído | Un componente del sistema dejó de responder | Contacte al técnico |
| 🟢 Servicio recuperado | El componente volvió a funcionar | Ninguna acción requerida |

---

## Escalaciones

Cuando el bot no puede atender algo, le avisa a usted por Telegram. Los casos más comunes:

- **El cliente envió un archivo de diseño** (STL, CAD, imagen para convertir): el bot no los procesa, le avisa a usted para que lo atienda directamente.
- **La cotización supera el límite configurado**: el bot le avisa para que usted revise y confirme personalmente.
- **El material se agotó en medio de una conversación**: el bot le informa al cliente y le notifica a usted.
- **El cliente pidió hablar con una persona**: el bot pausa la conversación y le avisa.

Cuando reciba una escalación, comuníquese directamente con el cliente por el canal que prefiera (WhatsApp, llamada, Telegram directamente). El bot no retoma la conversación solo después de una escalación.

---

## Respaldos

El sistema hace una copia de seguridad de la base de datos todos los días a las 8:00 a.m. automáticamente. Se conservan los últimos 7 días de respaldos.

No necesita hacer nada. Si alguna vez necesita restaurar datos (por ejemplo, después de un problema en el servidor), contacte al técnico y mencionele la fecha del respaldo que necesita.

---

## Obligaciones legales (Ley 8968 — Protección de Datos)

El sistema fue construido para cumplir con la **Ley 8968 de Protección de Datos Personales de Costa Rica**.

### Lo que ya hace el sistema automáticamente

- Solicita consentimiento explícito a cada cliente antes de guardar cualquier dato personal.
- Guarda todos los datos personales cifrados (nadie puede leerlos directamente en la base de datos).
- Permite borrar los datos de un cliente a petición (derecho al olvido).

### Lo que usted debe hacer antes de abrir al público

- [ ] **Registrar la base de datos ante PRODHAB** (Agencia de Protección de Datos de los Habitantes). Este trámite es obligatorio por ley antes de procesar datos de clientes. Contacte a PRODHAB en [prodhab.go.cr](https://www.prodhab.go.cr) para iniciar el registro.
- [ ] Definir cuánto tiempo conserva los datos de los clientes y comunicarlo en su política de privacidad.
- [ ] Preparar una respuesta estándar para cuando un cliente pida sus datos o pida que se borren (tiene 5 días hábiles para responder según la ley).

### Si un cliente pide ver sus propios datos

Puede usar el panel → Clientes → Ver datos para consultar la información y comunicársela al cliente. No envíe capturas de pantalla por canales no seguros.

---

## Preguntas frecuentes

**¿Qué pasa si el bot no responde?**  
Revise si recibió una alerta de "Servicio caído" en Telegram. Si no hay alerta y el bot sigue sin responder, contacte al técnico.

**¿Puedo cambiar los precios de los materiales?**  
Actualmente el precio por gramo está en la base de datos. Contacte al técnico para actualizar precios.

**¿Puedo agregar un material nuevo?**  
Sí, contacte al técnico. Requiere agregar el material directamente en la base de datos.

**¿El bot puede mandar mensajes a los clientes por su cuenta?**  
No. El bot solo responde cuando el cliente le escribe primero. No envía mensajes sin que el cliente inicie la conversación.

**¿Qué pasa si hay un corte de luz o internet en el servidor?**  
El sistema se recupera solo cuando regresa el servicio. El bot retoma las conversaciones activas en donde quedaron. Los respaldos automáticos protegen los datos.

**¿Quién ve los datos de mis clientes?**  
Solo usted, a través del panel de administración protegido con contraseña. El técnico que configuró el sistema no tiene acceso a los datos de clientes por diseño (los datos están cifrados con una clave que solo existe en el servidor de producción).
