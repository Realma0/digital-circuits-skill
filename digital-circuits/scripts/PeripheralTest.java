import de.neemann.digital.cli.CircuitLoader;
import de.neemann.digital.FileLocator;
import de.neemann.digital.core.Model;
import de.neemann.digital.core.ErrorDetector;
import de.neemann.digital.core.ModelEventType;
import de.neemann.digital.core.Node;
import de.neemann.digital.core.ObservableValue;
import de.neemann.digital.core.Signal;
import de.neemann.digital.core.element.Keys;
import de.neemann.digital.core.memory.DataField;
import de.neemann.digital.core.memory.importer.Importer;
import de.neemann.digital.core.memory.rom.ROMInterface;
import de.neemann.digital.core.memory.RAMInterface;
import de.neemann.digital.core.wiring.Clock;
import de.neemann.digital.draw.model.ModelCreator;
import de.neemann.digital.draw.model.ModelEntry;
import de.neemann.digital.draw.elements.VisualElement;
import de.neemann.digital.gui.components.graphics.GraphicCard;
import de.neemann.digital.gui.components.terminal.Keyboard;
import de.neemann.digital.gui.ProgramMemoryLoader;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Queue;
import java.util.Set;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.function.Function;

/** Runs declarative peripheral scenarios against a fresh Digital model for each case. */
public final class PeripheralTest {
    private static final Set<String> STEP_FIELDS =
            Set.of("name", "keys", "inputs", "ticks", "consumed", "ram", "pixels", "screen_zero", "signals", "until", "phases");
    private static final Set<String> PHASES = Set.of("before", "rising", "falling");

    private static void require(boolean condition, String message) {
        if (!condition)
            throw new IllegalArgumentException(message);
    }

    private static void fields(JSONObject object, Set<String> allowed) {
        for (String key : object.keySet())
            require(allowed.contains(key), "Unknown field: " + key);
    }

    private static long word(Object value, String context) {
        String literal = value.toString();
        boolean hex = value instanceof String && literal.matches("0[xX][0-9a-fA-F]+");
        require(hex || (value instanceof Number && literal.matches("[0-9]+")),
                context + " must be an unsigned JSON integer or a 0x-prefixed string.");
        try {
            return hex ? Long.parseUnsignedLong(literal.substring(2), 16) : Long.parseUnsignedLong(literal);
        } catch (NumberFormatException error) {
            throw new IllegalArgumentException(context + " exceeds 64 bits.");
        }
    }

    private static int integer(Object value, String context) {
        long n = word(value, context);
        require(n >= 0 && n <= Integer.MAX_VALUE, context + " exceeds the supported range.");
        return (int) n;
    }

    private static void equal(long expected, long actual, String context) {
        require(expected == actual, context + ": expected " + Long.toUnsignedString(expected)
                + ", observed " + Long.toUnsignedString(actual) + ".");
    }

    private static <T> T select(List<T> choices, String label, Function<T, String> name, String type) {
        List<T> matches = new ArrayList<>();
        for (T choice : choices)
            if (label == null || label.equals(name.apply(choice)))
                matches.add(choice);
        require(matches.size() == 1, "Expected one " + type + (label == null ? "" : " labelled '" + label + "'")
                + ", found " + matches.size() + ".");
        return matches.get(0);
    }

    private static ModelEntry element(ModelCreator creator, Class<?> type, String label, boolean ram) {
        List<ModelEntry> choices = new ArrayList<>();
        for (ModelEntry entry : creator) {
            Object component = entry.getElement();
            if (type.isInstance(component) && (!ram || !(component instanceof GraphicCard)))
                choices.add(entry);
        }
        return select(choices, label, entry -> entry.getVisualElement().getElementAttributes().getLabel(),
                ram ? "RAM" : type.getSimpleName());
    }

    private static ObservableValue clock(Model model, String label) {
        if (label == null)
            return select(model.getClocks(), null, Clock::getLabel, "Clock").getClockOutput();
        List<ObservableValue> signals = new ArrayList<>();
        for (Clock candidate : model.getClocks())
            if (label.equals(candidate.getLabel()))
                signals.add(candidate.getClockOutput());
        for (Signal input : model.getInputs())
            if (label.equals(input.getName()) && !signals.contains(input.getValue()))
                signals.add(input.getValue());
        require(signals.size() == 1 && signals.get(0).getBits() == 1,
                "Expected one single-bit clock named '" + label + "'.");
        return signals.get(0);
    }

    private static final class KeyQueue implements Keyboard.KeyboardInterface {
        private final Queue<Integer> pending = new ArrayDeque<>();
        private int consumed;

        private void add(int code) {
            require(code > 0 && code <= 65535 && (code < 0xd800 || code > 0xdfff),
                    "Key codes must be nonzero 16-bit character codes.");
            pending.add(code);
        }

        void append(Object keys) {
            if (keys instanceof String) {
                ((String) keys).codePoints().forEach(this::add);
            } else {
                require(keys instanceof JSONArray, "keys must be a string or an array of character codes.");
                JSONArray codes = (JSONArray) keys;
                for (int i = 0; i < codes.length(); i++)
                    add(integer(codes.get(i), "Key code"));
            }
        }

        @Override public int getChar() {
            return pending.isEmpty() ? 0 : pending.peek();
        }

        @Override public void deleteFirstChar() {
            if (pending.poll() != null)
                consumed++;
        }
    }

    private static final class Display {
        private final String label;
        private final int width;
        private final int height;
        private final int base;
        private final GraphicCard card;

        Display(ModelCreator creator, JSONObject description) {
            fields(description, Set.of("label", "width", "height", "base"));
            label = description.getString("label");
            ModelEntry entry = element(creator, GraphicCard.class, label, false);
            card = (GraphicCard) entry.getElement();
            var attrs = entry.getVisualElement().getElementAttributes();
            width = integer(description.get("width"), "Screen width");
            height = integer(description.get("height"), "Screen height");
            base = integer(description.has("base") ? description.get("base") : 0, "Screen address base");
            equal(width, attrs.get(Keys.GRAPHIC_WIDTH), "Screen '" + label + "' width");
            equal(height, attrs.get(Keys.GRAPHIC_HEIGHT), "Screen '" + label + "' height");
            require(base + (long) width * height <= card.getSize(), "Screen rectangle exceeds its memory.");
        }

        int pixels(JSONArray rows) {
            require(rows.length() == height, "Expected " + height + " pixel rows.");
            DataField memory = card.getMemory();
            for (int y = 0; y < height; y++) {
                JSONArray row = rows.getJSONArray(y);
                require(row.length() == width, "Pixel row " + y + " needs " + width + " values.");
                for (int x = 0; x < width; x++) {
                    int address = base + y * width + x;
                    String location = "Screen '" + label + "' pixel (" + x + ", " + y + "), address " + address;
                    equal(word(row.get(x), location), memory.getDataWord(address), location);
                }
            }
            return Math.multiplyExact(width, height);
        }

        int zeroRanges(JSONArray ranges) {
            int checked = 0;
            DataField memory = card.getMemory();
            for (int i = 0; i < ranges.length(); i++) {
                JSONObject range = ranges.getJSONObject(i);
                fields(range, Set.of("start", "count"));
                int start = integer(range.get("start"), "Screen range start");
                int count = integer(range.get("count"), "Screen range count");
                require(start + (long) count <= card.getSize(), "Screen range exceeds its memory.");
                for (int offset = 0; offset < count; offset++)
                    equal(0, memory.getDataWord(start + offset), "Screen '" + label + "' address " + (start + offset));
                checked = Math.addExact(checked, count);
            }
            return checked;
        }
    }

    private static int checkRam(ModelCreator creator, JSONObject expectations) {
        int checked = 0;
        for (String label : expectations.keySet()) {
            RAMInterface ram = (RAMInterface) element(creator, RAMInterface.class, label, true).getElement();
            JSONObject words = expectations.getJSONObject(label);
            for (String key : words.keySet()) {
                require(key.matches("0|[1-9][0-9]*"), "RAM addresses must be decimal: " + key);
                int address = Integer.parseInt(key);
                require(address < ram.getSize(), "RAM '" + label + "' address " + key + " exceeds its capacity.");
                String location = "RAM '" + label + "' address " + key;
                equal(word(words.get(key), location), ram.getMemory().getDataWord(address), location);
                checked++;
            }
        }
        return checked;
    }

    private static ObservableValue signal(Model model, String name) {
        List<ObservableValue> matches = new ArrayList<>();
        for (List<Signal> group : List.of(model.getSignals(), model.getInputs(), model.getOutputs()))
            for (Signal signal : group)
                if (name.equals(signal.getName()) && !matches.contains(signal.getValue()))
                    matches.add(signal.getValue());
        require(matches.size() == 1, "Expected one signal named '" + name + "', found " + matches.size() + ".");
        return matches.get(0);
    }

    private static BooleanSupplier signalCheck(ObservableValue signal, Object expected, String label) {
        long mask = -1L >>> (64 - signal.getBits());
        if (expected instanceof JSONObject) {
            JSONObject pattern = (JSONObject) expected;
            fields(pattern, Set.of("bits"));
            String bits = pattern.getString("bits");
            require(bits.length() == signal.getBits() && bits.matches("[01zZ?]+") && !bits.matches("[?]+"),
                    "Signal '" + label + "' needs " + signal.getBits() + " MSB-first bits (0, 1, z or ?).");
            return () -> {
                for (int i = 0; i < bits.length(); i++) {
                    char want = Character.toLowerCase(bits.charAt(i));
                    if (want != '?' && want != bitAt(signal, bits.length() - 1 - i))
                        return false;
                }
                return true;
            };
        }
        if (expected instanceof String && ((String) expected).equalsIgnoreCase("z"))
            return () -> signal.getHighZ() == mask;
        long value = word(expected, "Signal '" + label + "'");
        require((value & ~mask) == 0, "Signal '" + label + "' expected " + expected
                + " exceeds its " + signal.getBits() + "-bit width.");
        return () -> signal.getHighZ() == 0 && value == signal.getValue();
    }

    private static char bitAt(ObservableValue signal, int index) {
        long bit = 1L << index;
        if ((signal.getHighZ() & bit) != 0)
            return 'z';
        return (signal.getValue() & bit) != 0 ? '1' : '0';
    }

    private static String bitString(ObservableValue signal) {
        StringBuilder bits = new StringBuilder();
        for (int i = signal.getBits() - 1; i >= 0; i--)
            bits.append(bitAt(signal, i));
        return bits.toString();
    }

    private static String observed(ObservableValue signal) {
        return signal.getHighZ() == 0 ? Long.toUnsignedString(signal.getValue()) : bitString(signal);
    }

    private static final class Trace {
        private final Map<String, ObservableValue> watched = new LinkedHashMap<>();
        private final Queue<JSONObject> samples = new ArrayDeque<>();

        private final boolean exact;

        Trace(Model model, JSONArray names, boolean exact) {
            this.exact = exact;
            if (names != null)
                for (int i = 0; i < names.length(); i++) {
                    String name = names.getString(i);
                    watched.put(name, signal(model, name));
                }
        }

        void sample(int step, long tick, String phase) {
            if (watched.isEmpty())
                return;
            JSONObject values = new JSONObject();
            watched.forEach((name, value) -> values.put(name, exact ? bitString(value) : observed(value)));
            if (!exact && samples.size() == 64)
                samples.remove();
            samples.add(new JSONObject().put("step", step).put("tick", tick).put("phase", phase).put("signals", values));
        }
    }

    private static Path programFile(Path root, JSONObject program) throws Exception {
        Path reference = Path.of(program.getString("file"));
        require(!reference.isAbsolute(), "Program image must be project-relative.");
        Path file = root.resolve(reference).toRealPath();
        require(file.startsWith(root) && Files.isRegularFile(file), "Program image must be a local file.");
        return file;
    }

    private static VisualElement prepareRom(CircuitLoader loader, JSONObject program) {
        if (program == null)
            return null;
        fields(program, Set.of("file", "big_endian", "rom", "word_bits", "highest_word"));
        if (!program.has("rom"))
            return null;
        String label = program.getString("rom");
        List<VisualElement> candidates = new ArrayList<>();
        for (VisualElement part : loader.getCircuit().getElements())
            if (Set.of("ROM", "ROMDualPort").contains(part.getElementName()))
                candidates.add(part);
        VisualElement rom = select(candidates, label, part -> part.getElementAttributes().getLabel(), "top-level ROM");
        var attrs = rom.getElementAttributes();
        if (program.has("word_bits"))
            equal(integer(program.get("word_bits"), "Program word width"), attrs.getBits(), "ROM '" + label + "' width");
        if (program.has("highest_word")) {
            long highest = word(program.get("highest_word"), "Highest program word address");
            long capacity = 1L << attrs.get(Keys.ADDR_BITS);
            require(Long.compareUnsigned(highest, capacity) < 0, "Program word address 0x"
                    + Long.toUnsignedString(highest, 16) + " exceeds ROM '" + label + "' capacity of " + capacity + " words.");
        }
        // This circuit is an in-memory test copy. Digital must not load a stale editor image before the test.
        attrs.set(Keys.AUTO_RELOAD_ROM, false);
        return rom;
    }

    private static void loadProgram(Path root, JSONObject program, ModelCreator creator, Model model,
                                    VisualElement rom) throws Exception {
        Path file = programFile(root, program);
        boolean big = program.optBoolean("big_endian", false);
        if (rom == null) {
            new ProgramMemoryLoader(file.toFile(), big).preInit(model);
            return;
        }
        for (ModelEntry entry : creator) {
            if (entry.getVisualElement() == rom && entry.getElement() instanceof ROMInterface) {
                var attrs = rom.getElementAttributes();
                ((ROMInterface) entry.getElement()).setData(Importer.read(file.toFile(), attrs.getBits(), big));
                return;
            }
        }
        throw new IllegalArgumentException("Digital did not instantiate the selected program ROM.");
    }

    private static int checkSignals(Model model, JSONObject expectedValues, String location) {
        for (String label : new java.util.TreeSet<>(expectedValues.keySet())) {
            ObservableValue value = signal(model, label);
            Object expected = expectedValues.get(label);
            if (!signalCheck(value, expected, label).getAsBoolean())
                throw new IllegalArgumentException(location + ": signal '" + label + "' expected " + expected
                        + ", observed " + (expected instanceof JSONObject ? bitString(value) : observed(value)) + ".");
        }
        return expectedValues.length();
    }

    private static final class Events {
        private final String name;
        private final String phase;
        private final JSONObject when;
        private final List<BooleanSupplier> trigger = new ArrayList<>();
        private final JSONArray expected;
        private final JSONArray windows;
        private long samples;
        private int seen;

        Events(Model model, JSONObject rule) {
            fields(rule, Set.of("name", "phase", "when", "expect", "windows"));
            name = rule.getString("name");
            phase = rule.has("phase") ? rule.getString("phase") : "before";
            when = rule.getJSONObject("when");
            expected = rule.getJSONArray("expect");
            windows = rule.has("windows") ? rule.getJSONArray("windows") : null;
            if (windows != null) {
                require(windows.length() == expected.length(),
                        "Provide one [earliest, latest] tick window per expected event for " + name + ".");
                for (int i = 0; i < windows.length(); i++) {
                    JSONArray w = windows.getJSONArray(i);
                    require(w.length() == 2, "Expected two tick bounds for " + name + ".");
                    int first = integer(w.get(0), "Earliest tick"), last = integer(w.get(1), "Latest tick");
                    require(first > 0 && first <= last, "Use 1-based, inclusive ordered tick bounds for " + name + ".");
                }
            }
            require(PHASES.contains(phase) && when.length() > 0, "Invalid event phase or empty trigger for '" + name + "'.");
            for (String label : new java.util.TreeSet<>(when.keySet()))
                trigger.add(signalCheck(signal(model, label), when.get(label), label));
        }

        int sample(Model model, String phaseNow, long tick) {
            if (!phase.equals(phaseNow))
                return 0;
            samples++;
            if (windows != null && seen < expected.length() && tick > windows.getJSONArray(seen).getInt(1))
                throw new IllegalArgumentException("Tick " + tick + " " + phase + ", event '" + name + "' #"
                        + (seen + 1) + " missed tick window " + windows.getJSONArray(seen) + ".");
            for (BooleanSupplier condition : trigger)
                if (!condition.getAsBoolean())
                    return 0;
            String location = "Tick " + tick + " " + phase + ", event '" + name + "' #" + (seen + 1);
            if (seen == expected.length()) {
                JSONObject values = new JSONObject();
                JSONObject last = seen == 0 ? when : expected.getJSONObject(seen - 1);
                for (String label : last.keySet())
                    values.put(label, observed(signal(model, label)));
                throw new IllegalArgumentException(location + ": unexpected extra event at sample " + samples
                        + ". Expected end of stream, observed " + values + ".");
            }
            if (windows != null)
                require(tick >= windows.getJSONArray(seen).getInt(0),
                        location + " occurred before tick window " + windows.getJSONArray(seen) + ".");
            return 1 + checkSignals(model, expected.getJSONObject(seen++), location);
        }

        void finish() {
            String counts = "Event '" + name + "' (" + phase + "): " + samples + " samples, " + seen + " matches";
            require(samples > 0, counts + ". Run at least one tick at this phase.");
            if (seen < expected.length())
                throw new IllegalArgumentException(counts + ", expected " + expected.length()
                        + " matches. Missing transaction #" + (seen + 1) + ": expected "
                        + expected.getJSONObject(seen) + ", observed no transaction.");
            System.out.println(counts + ".");
        }
    }

    private static final class DriverRule {
        final String name;
        final Set<String> phases = new HashSet<>();
        final Map<String, ObservableValue> enables = new LinkedHashMap<>();
        final Set<String> activeHigh = new HashSet<>();
        long samples;

        DriverRule(Model model, JSONObject rule) {
            fields(rule, Set.of("name", "enables", "phases"));
            name = rule.getString("name");
            Set<String> all = Set.of("inputs", "before", "rising", "falling");
            if (rule.has("phases")) {
                JSONArray selected = rule.getJSONArray("phases");
                for (int i = 0; i < selected.length(); i++)
                    phases.add(selected.getString(i));
                require(!phases.isEmpty() && all.containsAll(phases), "Invalid driver rule phases for " + name);
            } else {
                phases.addAll(all);
            }
            JSONObject labels = rule.getJSONObject("enables");
            require(labels.length() >= 2, "Driver rule '" + name + "' needs at least two enables.");
            for (String label : labels.keySet()) {
                ObservableValue value = signal(model, label);
                int active = integer(labels.get(label), "Driver active level");
                require(value.getBits() == 1 && active <= 1, "Driver '" + label + "' needs a one-bit enable and level.");
                enables.put(label, value);
                if (active == 1)
                    activeHigh.add(label);
            }
        }

        void sample(String phase, long tick) {
            if (!phases.contains(phase))
                return;
            samples++;
            String active = null;
            for (var entry : enables.entrySet()) {
                String label = entry.getKey();
                ObservableValue value = entry.getValue();
                String location = "Tick " + tick + " " + phase + ", bus '" + name + "': ";
                require(value.getHighZ() == 0, location + "high-Z enable '" + label + "'.");
                if ((value.getValue() != 0) == activeHigh.contains(label)) {
                    require(active == null, location + "overlapping drivers '" + active + "' and '" + label + "'.");
                    active = label;
                }
            }
        }
    }

    private static int checkPhase(Model model, JSONObject phases, List<Events> events, List<DriverRule> drivers,
                                  String phase, long tick) {
        for (DriverRule rule : drivers)
            rule.sample(phase, tick);
        int checked = phases.has(phase) ? checkSignals(model, phases.getJSONObject(phase), "Tick " + tick + " " + phase) : 0;
        for (Events event : events)
            checked += event.sample(model, phase, tick);
        return checked;
    }

    private static int runCase(String circuit, JSONObject spec, JSONObject scenario, JSONArray traces, Path programRoot,
                               boolean capture) throws Exception {
        fields(scenario, Set.of("name", "steps", "program", "events", "drivers"));
        String name = scenario.getString("name");
        JSONArray steps = scenario.getJSONArray("steps");
        int checked = 0;
        int index = 0;
        long elapsedTicks = 0;
        Trace trace = null;
        Model model = null;
        try {
            CircuitLoader loader = new CircuitLoader(circuit);
            JSONObject program = scenario.has("program") ? scenario.getJSONObject("program") : null;
            VisualElement rom = prepareRom(loader, program);
            ModelCreator creator = new ModelCreator(loader.getCircuit(), loader.getLibrary());
            model = creator.createModel(false);
            ErrorDetector errors = new ErrorDetector();
            model.addObserver(errors);
            KeyQueue keys = new KeyQueue();
            Keyboard keyboard = spec.has("keyboard") ? (Keyboard) element(creator, Keyboard.class,
                    spec.getString("keyboard"), false).getElement() : null;
            if (keyboard != null)
                keyboard.setKeyboard(keys);
            Display screen = spec.has("screen") ? new Display(creator, spec.getJSONObject("screen")) : null;
            ObservableValue clock = null;
            List<Events> events = new ArrayList<>();
            List<DriverRule> drivers = new ArrayList<>();
            if (scenario.has("drivers")) {
                JSONArray checks = scenario.getJSONArray("drivers");
                for (int i = 0; i < checks.length(); i++)
                    drivers.add(new DriverRule(model, checks.getJSONObject(i)));
            }
            if (scenario.has("events")) {
                JSONArray rules = scenario.getJSONArray("events");
                for (int i = 0; i < rules.length(); i++)
                    events.add(new Events(model, rules.getJSONObject(i)));
            }
            if (program != null)
                loadProgram(programRoot, program, creator, model, rom);
            else {
                var attrs = loader.getCircuit().getAttributes();
                if (attrs.get(Keys.PRELOAD_PROGRAM)) {
                    var image = new FileLocator(attrs.get(Keys.PROGRAM_TO_PRELOAD))
                            .setBaseFile(Path.of(circuit).toFile()).locate();
                    new ProgramMemoryLoader(image, attrs.get(Keys.BIG_ENDIAN_SETTING)).preInit(model);
                }
            }
            trace = new Trace(model, spec.has("trace") ? spec.getJSONArray("trace") : null, capture);
            model.init(false);
            errors.check();
            for (; index < steps.length(); index++) {
                JSONObject step = steps.getJSONObject(index);
                fields(step, STEP_FIELDS);
                if (step.has("keys")) {
                    require(keyboard != null, "Configure a keyboard to queue keys.");
                    keys.append(step.get("keys"));
                    keyboard.writeOutputs();
                }
                if (step.has("inputs")) {
                    JSONObject inputs = step.getJSONObject("inputs");
                    for (String label : inputs.keySet()) {
                        ObservableValue input = select(model.getInputs(), label, Signal::getName, "input").getValue();
                        long value = word(inputs.get(label), "Input '" + label + "'");
                        require(64 - Long.numberOfLeadingZeros(value) <= input.getBits(),
                                "Input '" + label + "' exceeds its width.");
                        input.setValue(value);
                    }
                }
                model.doStep(false);
                errors.check();
                int ticks = integer(step.has("ticks") ? step.get("ticks") : 0, "Clock ticks");
                JSONObject phases = step.has("phases") ? step.getJSONObject("phases") : new JSONObject();
                fields(phases, PHASES);
                require(ticks > 0 || phases.length() == 0, "Phase assertions require a positive tick count.");
                JSONObject until = step.has("until") ? step.getJSONObject("until") : null;
                ObservableValue stop = null;
                String stopName = "";
                Object stopValue = null;
                BooleanSupplier stopReached = null;
                if (until != null) {
                    fields(until, Set.of("signal", "value"));
                    stopName = until.getString("signal");
                    stop = signal(model, stopName);
                    stopValue = until.get("value");
                    stopReached = signalCheck(stop, stopValue, stopName);
                }
                if (ticks > 0 && clock == null) {
                    clock = clock(model, spec.has("clock") ? spec.getString("clock") : null);
                    clock.setBool(false);
                    model.doStep(false);
                    errors.check();
                }
                trace.sample(index + 1, elapsedTicks, "inputs");
                for (DriverRule rule : drivers)
                    rule.sample("inputs", elapsedTicks);
                long startTick = elapsedTicks;
                for (int i = 0; i < ticks && (stopReached == null || !stopReached.getAsBoolean()); i++) {
                    elapsedTicks++;
                    trace.sample(index + 1, elapsedTicks, "before");
                    checked += checkPhase(model, phases, events, drivers, "before", elapsedTicks);
                    clock.setBool(true);
                    model.doStep(false);
                    errors.check();
                    trace.sample(index + 1, elapsedTicks, "rising");
                    checked += checkPhase(model, phases, events, drivers, "rising", elapsedTicks);
                    clock.setBool(false);
                    model.doStep(false);
                    errors.check();
                    trace.sample(index + 1, elapsedTicks, "falling");
                    checked += checkPhase(model, phases, events, drivers, "falling", elapsedTicks);
                }
                require(phases.length() == 0 || elapsedTicks > startTick, "The stop condition skipped all phase assertions.");
                if (stopReached != null) {
                    require(stopReached.getAsBoolean(),
                            "Tick " + elapsedTicks + ": timed out waiting for '" + stopName + "' = " + stopValue
                            + ", observed " + observed(stop) + ".");
                    checked++;
                }
                if (step.has("signals"))
                    checked += checkSignals(model, step.getJSONObject("signals"), "Tick " + elapsedTicks);
                if (step.has("consumed")) {
                    require(keyboard != null, "Configure a keyboard to check consumed keys.");
                    equal(integer(step.get("consumed"), "Consumed keys"), keys.consumed, "Consumed keys");
                    checked++;
                }
                if (step.has("ram"))
                    checked += checkRam(creator, step.getJSONObject("ram"));
                if (step.has("pixels") || step.has("screen_zero")) {
                    require(screen != null, "Configure a screen to check its memory.");
                    if (step.has("pixels"))
                        checked += screen.pixels(step.getJSONArray("pixels"));
                    if (step.has("screen_zero"))
                        checked += screen.zeroRanges(step.getJSONArray("screen_zero"));
                }
            }
            for (Events event : events) {
                event.finish();
                checked++;
            }
            for (DriverRule rule : drivers) {
                require(rule.samples > 0, "Driver rule '" + rule.name + "' had zero samples.");
                checked++;
            }
            if (!capture) {
                require(checked > 0, "Expected at least one peripheral assertion.");
                System.out.println(name + ": passed (" + checked + " checked values)");
            }
            return checked;
        } catch (IllegalArgumentException | JSONException error) {
            String location = index < steps.length() ? "step " + (index + 1) : "end of case";
            if (index < steps.length() && steps.optJSONObject(index) != null && steps.getJSONObject(index).has("name"))
                location += " (" + steps.getJSONObject(index).optString("name") + ")";
            throw new IllegalArgumentException(name + ", " + location + ": " + error.getMessage(), error);
        } finally {
            if (trace != null && !trace.watched.isEmpty())
                traces.put(new JSONObject().put("case", name).put("samples", new JSONArray(trace.samples)));
            if (model != null)
                model.close();
        }
    }

    private static JSONArray capture(String file, JSONObject config, JSONObject scenario) throws Exception {
        JSONArray traces = new JSONArray();
        runCase(file, config, scenario, traces, Path.of(file).getParent(), true);
        return traces.getJSONObject(0).getJSONArray("samples");
    }

    /** The native model already connects observers across flattened subcircuit ports. */
    private static void requireAcyclic(String circuit) throws Exception {
        CircuitLoader loader = new CircuitLoader(circuit);
        Model model = new ModelCreator(loader.getCircuit(), loader.getLibrary()).createModel(false);
        try {
            Map<Node, List<Node>> edges = new LinkedHashMap<>();
            Map<Node, Integer> degrees = new LinkedHashMap<>();
            for (Node node : model.getNodes()) {
                edges.put(node, new ArrayList<>());
                degrees.put(node, 0);
            }
            for (Node source : model.getNodes())
                for (ObservableValue value : source.getOutputs())
                    if (value.getObservers() != null)
                        for (var consumer : value.getObservers())
                            if (degrees.containsKey(consumer)) {
                                Node target = (Node) consumer;
                                edges.get(source).add(target);
                                degrees.put(target, degrees.get(target) + 1);
                            }
            Queue<Node> ready = new ArrayDeque<>();
            degrees.forEach((node, degree) -> { if (degree == 0) ready.add(node); });
            int visited = 0;
            while (!ready.isEmpty()) {
                Node node = ready.remove();
                visited++;
                for (Node target : edges.get(node))
                    if (degrees.merge(target, -1, Integer::sum) == 0)
                        ready.add(target);
            }
            require(visited == degrees.size(), circuit + ": combinational feedback requires sequential analysis.");
        } finally {
            model.close();
        }
    }

    private static void compare(String reference, String candidate, JSONObject config, Path result) throws Exception {
        int depth = config.getInt("depth"), width = config.getInt("width");
        int count = 1 << (depth * width);
        boolean sequential = config.has("clock");
        if (!sequential) {
            requireAcyclic(reference);
            if (!reference.equals(candidate))
                requireAcyclic(candidate);
        }
        JSONArray ports = config.getJSONArray("ports");
        JSONObject scenario = new JSONObject().put("name", "Circuit comparison");
        for (int sequence = 0; sequence < count; sequence++) {
            JSONArray steps = new JSONArray();
            for (int cycle = sequential ? -1 : 0; cycle < depth; cycle++) {
                boolean reset = cycle < 0;
                int vector = reset ? 0 : sequence >> ((depth - 1 - cycle) * width);
                JSONObject inputs = new JSONObject();
                for (int j = ports.length()-1; j >= 0; j--) {
                    JSONObject port = ports.getJSONObject(j);
                    int bits = port.getInt("bits");
                    inputs.put(port.getString("name"), vector & ((1 << bits)-1));
                    vector >>= bits;
                }
                if (sequential) {
                    int active = config.getInt("active");
                    inputs.put(config.getString("reset"), reset ? active : 1-active);
                }
                steps.put(new JSONObject().put("inputs", inputs).put("ticks", sequential ? 1 : 0));
            }
            scenario.put("steps", steps);
            JSONArray left = capture(reference, config, scenario), right = capture(candidate, config, scenario);
            require(left.length() == right.length(), "Inconsistent native sample counts.");
            for (int i = 0; i < left.length(); i++) {
                JSONObject sample = left.getJSONObject(i);
                String phase = sample.getString("phase");
                int step = sample.getInt("step");
                if (sequential && (phase.equals("inputs") || (step == 1 && phase.equals("before"))))
                    continue;
                JSONObject expected = sample.getJSONObject("signals"), actual = right.getJSONObject(i).getJSONObject("signals");
                for (String name : expected.keySet()) {
                    if (expected.getString(name).equals(actual.getString(name)))
                        continue;
                    JSONArray prefix = new JSONArray();
                    for (int s = 0; s < step; s++)
                        prefix.put(steps.getJSONObject(s));
                    JSONObject last = prefix.getJSONObject(step-1);
                    JSONObject check = new JSONObject().put(name, new JSONObject().put("bits", expected.getString(name)));
                    if (sequential)
                        last.put("phases", new JSONObject().put(phase, check));
                    else
                        last.put("signals", check);
                    scenario.put("steps", prefix);
                    JSONObject replay = new JSONObject().put("cases", new JSONArray().put(scenario));
                    if (sequential)
                        replay.put("clock", config.getString("clock"));
                    Files.writeString(result, replay.toString(2));
                    System.out.println("Difference at " + (sequential ? "cycle " + (step-1) : "vector " + sequence)
                            + " (" + phase + "), " + name + ": expected " + expected.getString(name)
                            + ", observed " + actual.getString(name));
                    return;
                }
            }
        }
        System.out.println("Compared " + count + (sequential ? " input sequences at depth " + depth : " input vectors")
                + ", outputs " + config.getJSONArray("trace") + ".");
    }

    /** An explicit drive starts a new observation interval, even if the values are unchanged. */
    private static final class Waves {
        private final Map<String, ObservableValue> probes = new LinkedHashMap<>();
        private final Map<String, String> previous = new LinkedHashMap<>();
        private final JSONArray samples = new JSONArray();
        private int step;
        private int total;

        void sample(boolean micro) {
            if (micro)
                step++;
            JSONObject changed = new JSONObject();
            for (Map.Entry<String, ObservableValue> probe : probes.entrySet()) {
                String name = probe.getKey(), bits = bitString(probe.getValue());
                if (!bits.equals(previous.put(name, bits)))
                    changed.put(name, bits);
            }
            if (changed.length() != 0) {
                require(++total <= 100000, "More than 100000 changed samples. Shorten the stimulus.");
                samples.put(new JSONObject().put("step", step).put("changes", changed));
            }
        }
    }

    private static void timing(String circuit, JSONObject spec, Path output) throws Exception {
        CircuitLoader loader = new CircuitLoader(circuit);
        Model model = new ModelCreator(loader.getCircuit(), loader.getLibrary()).createModel(false);
        try {
            ErrorDetector errors = new ErrorDetector();
            model.addObserver(errors);
            model.setRecoverFromOscillation(false);
            var attrs = loader.getCircuit().getAttributes();
            if (attrs.get(Keys.PRELOAD_PROGRAM)) {
                var file = new FileLocator(attrs.get(Keys.PROGRAM_TO_PRELOAD))
                        .setBaseFile(Path.of(circuit).toFile()).locate();
                new ProgramMemoryLoader(file, attrs.get(Keys.BIG_ENDIAN_SETTING)).preInit(model);
            }
            model.init(false);
            errors.check();
            Map<String, ObservableValue> inputs = new LinkedHashMap<>();
            JSONObject types = spec.getJSONObject("inputs");
            for (String name : types.keySet())
                inputs.put(name, types.getString(name).equals("Clock") ? clock(model, name)
                        : select(model.getInputs(), name, Signal::getName, "input").getValue());
            Waves waves = new Waves();
            JSONArray watch = spec.getJSONArray("probe");
            for (int i = 0; i < watch.length(); i++) {
                String name = watch.getString(i);
                waves.probes.put(name, inputs.containsKey(name) ? inputs.get(name) : signal(model, name));
            }
            model.addObserver(event -> waves.sample(true), ModelEventType.MICROSTEP);
            JSONArray stimuli = spec.getJSONArray("stimuli"), intervals = new JSONArray();
            for (int row = 0; row < stimuli.length(); row++) {
                JSONObject drive = stimuli.getJSONObject(row);
                waves.step = 0;
                int start = waves.samples.length();
                for (var pair : inputs.entrySet()) {
                    String value = drive.getString(pair.getKey());
                    if (value.equals("Z"))
                        pair.getValue().setToHighZ();
                    else
                        pair.getValue().setValue(Long.parseUnsignedLong(value));
                }
                waves.sample(false);
                model.doStep(false);
                errors.check();
                waves.sample(false);
                intervals.put(new JSONObject().put("start", start).put("end", waves.samples.length())
                        .put("steps", waves.step));
            }
            Files.writeString(output, new JSONObject().put("samples", waves.samples)
                    .put("intervals", intervals).toString());
        } finally {
            model.close();
        }
    }

    public static void main(String[] args) throws Exception {
        if (args[0].equals("--timing")) {
            timing(args[1], new JSONObject(Files.readString(Path.of(args[2]))), Path.of(args[3]));
            return;
        }
        if (args[0].equals("--compare")) {
            compare(args[1], args[2], new JSONObject(Files.readString(Path.of(args[3]))), Path.of(args[4]));
            return;
        }
        JSONArray traces = new JSONArray();
        int status = 0;
        try {
            JSONObject spec = new JSONObject(Files.readString(Path.of(args[1])));
            fields(spec, Set.of("keyboard", "clock", "screen", "cases", "trace"));
            JSONArray cases = spec.getJSONArray("cases");
            require(cases.length() > 0, "Provide at least one peripheral scenario.");
            long checked = 0;
            Path root = args.length == 4 ? Path.of(args[3]).toRealPath() : Path.of(args[0]).toRealPath().getParent();
            for (int i = 0; i < cases.length(); i++)
                checked += runCase(args[0], spec, cases.getJSONObject(i), traces, root, false);
            System.out.println("Peripheral scenarios passed: " + cases.length() + " cases, " + checked + " checked values.");
        } catch (IllegalArgumentException | JSONException error) {
            System.err.println(error.getMessage());
            status = 1;
        } finally {
            if (args.length >= 3 && !args[2].isEmpty())
                Files.writeString(Path.of(args[2]), traces.toString(2) + "\n");
        }
        if (status != 0)
            System.exit(status);
    }
}
