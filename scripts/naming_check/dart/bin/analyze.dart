import 'dart:convert';
import 'dart:io';
import 'package:analyzer/dart/analysis/analysis_context_collection.dart';
import 'package:analyzer/dart/analysis/results.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:analyzer/dart/ast/visitor.dart';
import 'package:analyzer/dart/element/element.dart';

Element canonical(Element element) {
  element = element.baseElement;
  if (element is PropertyAccessorElement) element = element.variable;
  if (element is PatternVariableElement && element.join != null)
    element = element.join!;
  return element.baseElement;
}

class Inventory extends GeneralizingAstVisitor<void> {
  final ResolvedUnitResult unit;
  final List<Map<String, dynamic>> rows;
  final Map<Element, List<Map<String, dynamic>>> declarations;
  final List<(Element, Map<String, dynamic>)> references;
  final Set<Element> seen = {};
  final Map<AstNode, int> complexityCache = {};
  final List<String> scopes = [];
  Inventory(this.unit, this.rows, this.declarations, this.references);

  Map<String, dynamic> position(int offset) {
    final location = unit.lineInfo.getLocation(offset);
    return {'line': location.lineNumber, 'column': location.columnNumber - 1};
  }

  String classOf(AstNode node) {
    AstNode? current = node.parent;
    while (current != null) {
      if (current is ClassDeclaration ||
          current is MixinDeclaration ||
          current is EnumDeclaration ||
          current is ExtensionDeclaration ||
          current is ExtensionTypeDeclaration) {
        return (current as Declaration).declaredFragment?.name ?? '<extension>';
      }
      current = current.parent;
    }
    return '';
  }

  int blockOf(AstNode node) {
    AstNode? current = node.parent;
    while (current != null) {
      if (current is Block) return current.offset;
      if (current is CatchClause) return current.body.offset;
      if (current is MethodDeclaration && current.body is BlockFunctionBody)
        return (current.body as BlockFunctionBody).block.offset;
      if (current is FunctionDeclaration &&
          current.functionExpression.body is BlockFunctionBody)
        return (current.functionExpression.body as BlockFunctionBody)
            .block
            .offset;
      current = current.parent;
    }
    return 0;
  }

  int enclosingComplexity(AstNode node) {
    AstNode? parent = node.parent;
    while (parent != null) {
      if (parent is FunctionExpression ||
          parent is MethodDeclaration ||
          parent is FunctionDeclaration ||
          parent is ConstructorDeclaration ||
          parent is PrimaryConstructorDeclaration)
        return complexity(parent);
      parent = parent.parent;
    }
    return 0;
  }

  int complexity(AstNode node) {
    if (complexityCache.containsKey(node)) return complexityCache[node]!;
    var count = 1;
    void walk(AstNode current) {
      if (current != node &&
          ((current is FunctionExpression && current.parent != node) ||
              current is FunctionDeclaration))
        return;
      if (current is IfStatement ||
          current is ForStatement ||
          current is WhileStatement ||
          current is DoStatement ||
          current is CatchClause ||
          current is ConditionalExpression ||
          current is SwitchCase ||
          (current is BinaryExpression &&
              ['&&', '||', '??'].contains(current.operator.lexeme)))
        count++;
      for (final child in current.childEntities.whereType<AstNode>()) {
        walk(child);
      }
    }

    walk(node);
    complexityCache[node] = count;
    return count;
  }

  Map<String, dynamic>? addDeclaration(
    Fragment? fragment,
    AstNode node, {
    String? kindOverride,
    List<String>? ownerScopes,
    int? sourceOffset,
    String? sourceName,
    Element? aliasTarget,
  }) {
    if (fragment == null) return null;
    final element = fragment.element;
    final name = sourceName ?? fragment.name;
    final offset = sourceOffset ?? fragment.nameOffset;
    if (name == null || offset == null || !seen.add(element)) return null;
    final kind =
        kindOverride ??
        (element is TypeParameterElement
            ? 'type_parameter'
            : element is FormalParameterElement
            ? 'parameter'
            : element is LocalVariableElement
            ? 'local'
            : element is ConstructorElement
            ? 'constructor'
            : element is GetterElement
            ? 'getter'
            : element is SetterElement
            ? 'setter'
            : element is ExecutableElement
            ? 'function'
            : element is VariableElement
            ? 'field'
            : 'type');
    final local =
        kind == 'local' ||
        kind == 'parameter' ||
        kind == 'type_parameter' ||
        element.enclosingElement is ExecutableElement;
    final owners = ownerScopes ?? scopes;
    final start = position(offset);
    final end = position(node.end);
    final row = <String, dynamic>{
      'name': name,
      'kind': kind,
      'visibility': local
          ? 'local'
          : name.startsWith('_')
          ? 'library'
          : 'public',
      'line': start['line'],
      'column': start['column'],
      'end_line': end['line'],
      'end_column': end['column'],
      'scope': owners.join('.'),
      'qualified': [...owners, name].join('.'),
      'block': blockOf(node),
      'class_scope': classOf(node),
      'references': <Map<String, dynamic>>[],
      'complexity':
          kind == 'function' ||
              kind == 'constructor' ||
              kind == 'getter' ||
              kind == 'setter'
          ? complexity(node)
          : 0,
      'enclosing_complexity': kind == 'local' || kind == 'parameter'
          ? enclosingComplexity(node)
          : 0,
      'signature': unit.content.substring(node.offset, offset + name.length),
      'overridable': node is MethodDeclaration && !node.isStatic,
      'binding_alias': aliasTarget != null,
      'resolver': 'analyzer-10.0.1',
    };
    if (aliasTarget != null) row['_alias_target'] = canonical(aliasTarget);
    rows.add(row);
    declarations.putIfAbsent(canonical(element), () => []).add(row);
    return row;
  }

  Element? writeTarget(AstNode node) {
    final parent = node.parent;
    if (parent is AssignmentExpression && parent.leftHandSide == node)
      return parent.writeElement;
    if (parent is PrefixExpression && parent.operand == node)
      return parent.writeElement;
    if (parent is PostfixExpression && parent.operand == node)
      return parent.writeElement;
    if (parent is PropertyAccess && parent.propertyName == node)
      return writeTarget(parent);
    if (parent is PrefixedIdentifier && parent.identifier == node)
      return writeTarget(parent);
    return null;
  }

  void addReference(Element? element, int offset, AstNode node) {
    if (element == null) return;
    references.add((
      canonical(element),
      {
        ...position(offset),
        'scope': scopes.join('.'),
        'block': blockOf(node),
        'class_scope': classOf(node),
      },
    ));
  }

  @override
  void visitNode(AstNode node) {
    if (node is PrimaryConstructorDeclaration) {
      final fragment = node.declaredFragment;
      addDeclaration(fragment, node, kindOverride: 'constructor');
      node.typeParameters?.accept(this);
      scopes.add(
        fragment == null || fragment.nameOffset == null
            ? '<constructor>'
            : fragment.name,
      );
      node.formalParameters.accept(this);
      scopes.removeLast();
      return;
    }
    // Analyzer 10 keeps this compatibility node for older resolved units.
    // ignore: deprecated_member_use
    if (node is RepresentationDeclaration) {
      addDeclaration(node.fieldFragment, node, kindOverride: 'field');
      final constructor = node.constructorFragment;
      addDeclaration(constructor, node, kindOverride: 'constructor');
      node.fieldType.accept(this);
      if (constructor != null) {
        for (final parameter in constructor.element.formalParameters) {
          addDeclaration(
            parameter.firstFragment,
            node,
            kindOverride: 'parameter',
            ownerScopes: [
              ...scopes,
              constructor.nameOffset == null
                  ? '<constructor>'
                  : constructor.name,
            ],
            sourceOffset: node.fieldName.offset,
            sourceName: node.fieldName.lexeme,
            aliasTarget: node.fieldFragment?.element,
          );
        }
      }
      return;
    }
    Fragment? fragment;
    if (node is Declaration) fragment = node.declaredFragment;
    if (node is FormalParameter) fragment = node.declaredFragment;
    if (node is DeclaredVariablePattern) fragment = node.declaredFragment;
    if (node is CatchClauseParameter) fragment = node.declaredFragment;
    Element? aliasTarget;
    if (fragment?.element case FieldFormalParameterElement parameter) {
      aliasTarget = parameter.field;
      if (parameter.field case var field?) {
        if (field.isOriginDeclaringFormalParameter ||
            (node is FormalParameter &&
                field.firstFragment.nameOffset == node.name?.offset &&
                field.firstFragment.libraryFragment.source.fullName ==
                    unit.path)) {
          addDeclaration(
            field.firstFragment,
            node,
            kindOverride: 'field',
            ownerScopes: scopes.take(scopes.length - 1).toList(),
            sourceOffset: node is FormalParameter ? node.name?.offset : null,
          );
        } else if (node is FormalParameter && node.name != null) {
          addReference(field, node.name!.offset, node);
        }
      }
    }
    if (fragment?.element case SuperFormalParameterElement parameter) {
      aliasTarget = parameter.superConstructorParameter;
      if (node is FormalParameter && node.name != null)
        addReference(aliasTarget, node.name!.offset, node);
    }
    final row = addDeclaration(
      fragment,
      node,
      sourceName: node is FormalParameter ? node.name?.lexeme : null,
      aliasTarget: aliasTarget,
    );
    var pushed = false;
    if (row != null &&
        [
          'type',
          'function',
          'constructor',
          'getter',
          'setter',
        ].contains(row['kind'])) {
      final kind = row['kind'];
      scopes.add(
        kind == 'getter' || kind == 'setter'
            ? '${row['name']}<$kind>'
            : row['name'] as String,
      );
      pushed = true;
    }
    if (node is ConstructorDeclaration && !pushed) {
      scopes.add('<constructor>');
      pushed = true;
    }
    if (node is FunctionExpression && node.parent is! FunctionDeclaration) {
      scopes.add('<callback@${node.offset}>');
      pushed = true;
    }
    if (node is SimpleIdentifier && !node.inDeclarationContext()) {
      addReference(node.element, node.offset, node);
      addReference(writeTarget(node), node.offset, node);
    }
    if (node is NamedType) addReference(node.element, node.name.offset, node);
    if (node is NamedExpression)
      addReference(node.element, node.name.label.offset, node);
    if (node is AssignedVariablePattern)
      addReference(node.element, node.name.offset, node);
    if (node is PatternField && node.element != null)
      addReference(node.element, node.name?.name?.offset ?? node.offset, node);
    if (node is BinaryExpression)
      addReference(node.element, node.operator.offset, node);
    if (node is AssignmentExpression)
      addReference(node.element, node.operator.offset, node);
    if (node is PrefixExpression)
      addReference(node.element, node.operator.offset, node);
    if (node is PostfixExpression)
      addReference(node.element, node.operator.offset, node);
    if (node is IndexExpression) {
      addReference(node.element, node.leftBracket.offset, node);
      addReference(writeTarget(node), node.leftBracket.offset, node);
    }
    super.visitNode(node);
    if (pushed) scopes.removeLast();
  }
}

Future<void> main(List<String> args) async {
  AnalysisContextCollection? collection;
  try {
    final root = Directory(args[0]).absolute.path;
    final files = (jsonDecode(File(args[1]).readAsStringSync()) as List)
        .cast<String>();
    collection = AnalysisContextCollection(includedPaths: [root]);
    final rows = <Map<String, dynamic>>[];
    final declarations = <Element, List<Map<String, dynamic>>>{};
    final references = <(Element, Map<String, dynamic>)>[];
    final exported = <Element>{};
    for (final path in files) {
      final result = await collection
          .contextFor('$root/$path')
          .currentSession
          .getResolvedUnit('$root/$path');
      if (result is! ResolvedUnitResult)
        throw StateError('Unresolved unit: $path (${result.runtimeType})');
      final syntaxErrors = result.diagnostics
          .where((e) => e.diagnosticCode.severity.name == 'ERROR')
          .toList();
      if (syntaxErrors.isNotEmpty)
        throw StateError('Resolution errors in $path: $syntaxErrors');
      for (final directive
          in result.unit.directives.whereType<ExportDirective>()) {
        final library = directive.libraryExport?.exportedLibrary;
        if (library != null) {
          final names = Map<String, Element>.from(
            library.exportNamespace.definedNames2,
          );
          for (final combinator in directive.libraryExport!.combinators) {
            if (combinator is ShowElementCombinator)
              names.removeWhere(
                (key, value) => !combinator.shownNames.contains(
                  key.endsWith('=') ? key.substring(0, key.length - 1) : key,
                ),
              );
            if (combinator is HideElementCombinator)
              names.removeWhere(
                (key, value) => combinator.hiddenNames.contains(
                  key.endsWith('=') ? key.substring(0, key.length - 1) : key,
                ),
              );
          }
          exported.addAll(names.values.map(canonical));
        }
      }
      final first = rows.length;
      final firstRef = references.length;
      result.unit.accept(Inventory(result, rows, declarations, references));
      for (final row in rows.skip(first)) {
        row['path'] = path;
        row['module'] = result.libraryElement.uri.path.replaceFirst(
          '$root/',
          '',
        );
      }
      for (var i = firstRef; i < references.length; i++) {
        references[i].$2['path'] = path;
        references[i].$2['module'] = result.libraryElement.uri.path
            .replaceFirst('$root/', '');
      }
    }
    for (final entry in declarations.entries) {
      if (exported.contains(entry.key)) {
        for (final row in entry.value) {
          row['visibility'] = 'exported';
        }
      }
    }
    for (final row in rows) {
      final target = row.remove('_alias_target') as Element?;
      if (target != null) {
        final targets = declarations[target];
        row['alias_of'] = targets != null && targets.isNotEmpty
            ? {
                'path': targets.first['path'],
                'qualified': targets.first['qualified'],
              }
            : {'library': target.library?.uri.toString(), 'name': target.name};
      }
    }
    final seenReferences = <(Element, String, int, int)>{};
    for (final (element, location) in references) {
      if (!seenReferences.add((
        element,
        location['path'] as String,
        location['line'] as int,
        location['column'] as int,
      )))
        continue;
      for (final row in declarations[element] ?? <Map<String, dynamic>>[]) {
        (row['references'] as List).add(location);
      }
    }
    stdout.writeln(
      jsonEncode({
        'version': 1,
        'declarations': rows,
        'coverage': 'references-within-analyzed-set',
        'complexity': 'AST branch count; nested functions excluded',
      }),
    );
  } catch (error, stack) {
    stderr.writeln('naming Dart resolver: $error\n$stack');
    exitCode = 2;
  } finally {
    await collection?.dispose();
  }
}
