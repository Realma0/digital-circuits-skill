import de.neemann.digital.cli.CircuitLoader;
import de.neemann.digital.core.Model;
import de.neemann.digital.core.element.ElementAttributes;
import de.neemann.digital.core.element.Keys;
import de.neemann.digital.core.element.Key;
import de.neemann.digital.core.element.ElementTypeDescription;
import de.neemann.digital.draw.elements.Circuit;
import de.neemann.digital.draw.elements.Pin;
import de.neemann.digital.draw.elements.VisualElement;
import de.neemann.digital.draw.library.ElementLibrary;
import de.neemann.digital.draw.library.ElementTypeDescriptionCustom;
import de.neemann.digital.draw.model.ModelCreator;
import de.neemann.digital.draw.model.Net;
import de.neemann.digital.draw.model.NetList;
import de.neemann.digital.draw.shapes.ShapeFactory;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/** Exposes native component metadata and validates a circuit model without test vectors. */
public final class ProjectModel {
    private static final Set<String> ORDINARY = Set.of("Clock", "Const", "And", "NAnd", "Or", "NOr",
            "XOr", "XNOr", "Not", "Add", "Sub", "Mul", "Register", "Counter", "Comparator", "BarrelShifter");

    private static JSONObject attributes(ElementTypeDescription part) {
        JSONObject fields = new JSONObject();
        for (var key : part.getAttributeList()) {
            Object value = key.getDefault();
            Object display = value instanceof Number || value instanceof Boolean || value instanceof String
                    ? value : value instanceof Enum ? ((Enum<?>) value).name() : JSONObject.NULL;
            JSONObject field = new JSONObject().put("type", key.getValueClass().getSimpleName())
                    .put("default", display);
            if (key instanceof Key.KeyInteger) {
                var numeric = (Key.KeyInteger) key;
                field.put("min", numeric.getMin()).put("max", numeric.getMax());
            }
            if (key instanceof Key.KeyEnum) {
                JSONArray choices = new JSONArray();
                for (var choice : ((Key.KeyEnum<?>) key).getValues())
                    choices.put(choice.name());
                field.put("choices", choices);
            }
            fields.put(key.getKey(), field);
        }
        return fields;
    }

    private static void schema(String request, String output) throws Exception {
        ElementLibrary library = new ElementLibrary();
        library.setRootFilePath(Path.of(request).getParent().toFile());
        JSONObject types = new JSONObject();
        JSONArray names = new JSONArray(Files.readString(Path.of(request)));
        for (int i = 0; i < names.length(); i++) {
            String type = names.getString(i);
            types.put(type, attributes(library.getElementType(type)));
        }
        Files.writeString(Path.of(output), types.toString());
    }

    private static void catalog(String type, File root, String output) throws Exception {
        ElementLibrary library = new ElementLibrary();
        library.setRootFilePath(root);
        ShapeFactory shapes = new ShapeFactory(library, true);
        String result;
        if (type.isEmpty()) {
            var names = new java.util.TreeSet<String>();
            for (ElementLibrary.ElementContainer part : library)
                names.add(part.getDescription().getName());
            result = new JSONArray(names).toString(2);
        } else {
            var part = library.getElementType(type);
            var element = new VisualElement(type).setShapeFactory(shapes);
            var fields = attributes(part);
            JSONArray pins = new JSONArray();
            for (Pin pin : element.getPins())
                pins.put(new JSONObject().put("name", pin.getName()).put("direction", pin.getDirection().toString())
                         .put("clock", pin.isClock()));
            result = new JSONObject().put("type", type).put("attributes", fields).put("default_pins", pins).toString(2);
        }
        java.nio.file.Files.writeString(java.nio.file.Path.of(output), result + "\n");
    }

    private static boolean ordinaryOutput(VisualElement element) {
        String kind = element.getElementName();
        if (ORDINARY.contains(kind))
            return true;
        if (!kind.equals("In"))
            return false;
        ElementAttributes attrs = element.getElementAttributes();
        return !attrs.get(Keys.IS_HIGH_Z) && !attrs.get(Keys.INPUT_DEFAULT).isHighZ();
    }

    private static void checkDrivers(Circuit circuit, ElementLibrary library, String path,
                                     Map<Circuit, Boolean> active, List<String> errors) throws Exception {
        if (active.put(circuit, true) != null)
            throw new IllegalArgumentException(path + ": recursive circuit instance.");
        NetList nets = new NetList(circuit);
        Map<Net, List<String>> drivers = new IdentityHashMap<>();
        Map<Net, Map<String, Integer>> portWidths = new IdentityHashMap<>();
        List<Net> order = new ArrayList<>();
        int i = 0;
        for (VisualElement part : circuit.getElements()) {
            String label = part.getElementAttributes().getLabel();
            String name = (label.isEmpty() ? part.getElementName() : label) + " #" + i;
            String type = part.getElementName();
            boolean source = ordinaryOutput(part);
            boolean port = type.equals("In") || type.equals("Out") || type.equals("Clock");
            if (source || port) {
                for (Pin pin : part.getPins()) {
                    Net net = nets.getNetOfPos(pin.getPos());
                    if (net != null) {
                        if (!drivers.containsKey(net))
                            order.add(net);
                        List<String> outputs = drivers.computeIfAbsent(net, key -> new ArrayList<>());
                        String endpoint = name + "." + pin.getName();
                        if (source && pin.getDirection().toString().equals("output"))
                            outputs.add(endpoint);
                        if (port)
                            portWidths.computeIfAbsent(net, key -> new LinkedHashMap<>()).put(
                                    endpoint, type.equals("Clock") ? 1 : part.getElementAttributes().get(Keys.BITS));
                    }
                }
            }
            if (part.getElementName().toLowerCase(java.util.Locale.ROOT).endsWith(".dig")) {
                var description = library.getElementType(part.getElementName());
                if (description instanceof ElementTypeDescriptionCustom) {
                    var child = ((ElementTypeDescriptionCustom) description).getResolvedCircuit(part.getElementAttributes());
                    checkDrivers(child, library, path + "/" + name, active, errors);
                }
            }
            i++;
        }
        for (Net net : order) {
            List<String> outputs = drivers.get(net);
            if (outputs.size() > 1)
                errors.add(path + ": multiple ordinary drivers: " + String.join(", ", outputs));
            Map<String, Integer> widths = portWidths.get(net);
            if (widths != null && widths.values().stream().distinct().count() > 1) {
                List<String> ports = new ArrayList<>();
                widths.forEach((name, width) -> ports.add(name + " = " + width + " bits"));
                errors.add(path + ": port width mismatch: " + String.join(", ", ports));
            }
        }
        active.remove(circuit);
    }

    private static void preflight(String input) throws Exception {
        CircuitLoader loader = new CircuitLoader(input);
        String name = new File(input).getName();
        List<String> errors = new ArrayList<>();
        Circuit circuit = ModelCreator.fixGenerics(loader.getCircuit(), loader.getLibrary());
        checkDrivers(circuit, loader.getLibrary(), name, new IdentityHashMap<>(), errors);
        if (!errors.isEmpty())
            throw new IllegalArgumentException(String.join("\n", errors));
        Model model = new ModelCreator(circuit, loader.getLibrary(), false).createModel(false);
        try {
            System.out.println(name + ": native model created (" + model.getNodes().size() + " nodes).");
        } finally {
            model.close();
        }
    }

    private static void preflightSheets(Path root) throws Exception {
        List<Path> sheets;
        try (var files = Files.walk(root)) {
            sheets = files.filter(Files::isRegularFile)
                    .filter(file -> file.toString().toLowerCase(java.util.Locale.ROOT).endsWith(".dig"))
                    .sorted().collect(java.util.stream.Collectors.toList());
        }
        List<String> failures = new ArrayList<>();
        for (Path sheet : sheets) {
            try {
                preflight(sheet.toString());
            } catch (Exception error) {
                failures.add(root.relativize(sheet) + ": " + error);
            }
        }
        if (!failures.isEmpty())
            throw new IllegalArgumentException("Standalone preflight failed for " + failures.size()
                    + " of " + sheets.size() + " sheets:\n" + String.join("\n", failures));
        System.out.println("Standalone preflight passed for " + sheets.size() + " packaged sheet(s).");
    }

    public static void main(String[] args) {
        try {
            if (args[0].equals("catalog"))
                catalog(args[1], new File(args[2]), args[3]);
            else if (args[0].equals("schema"))
                schema(args[1], args[2]);
            else if (args[0].equals("preflight-sheets"))
                preflightSheets(Path.of(args[1]).toAbsolutePath());
            else
                preflight(args[1]);
        } catch (Exception error) {
            String message = error.getMessage();
            System.err.println(error.getClass().getSimpleName() + (message == null ? "" : ": " + message));
            System.exit(1);
        }
    }
}
