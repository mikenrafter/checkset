import 'dart:convert';
import 'dart:io';
import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:analyzer/dart/ast/visitor.dart';

// Historical syntax proves named lexical identities only. Reach remains resolved
// by analyze.dart; anonymous scopes and unnamed constructors cannot supply votes.
class Names extends GeneralizingAstVisitor<void> {
  final List<Map<String, Object>> rows = [];
  final List<String> scopes = [];
  int functions = 0;
  @override
  void visitNode(AstNode node) {
    String? name;
    String? kind;
    if (node is ClassDeclaration) {
      name = node.namePart.typeName.lexeme;
      kind = 'type';
    }
    if (node is MixinDeclaration) {
      name = node.name.lexeme;
      kind = 'type';
    }
    if (node is EnumDeclaration) {
      name = node.namePart.typeName.lexeme;
      kind = 'type';
    }
    if (node is ExtensionTypeDeclaration) {
      name = node.primaryConstructor.typeName.lexeme;
      kind = 'type';
    }
    if (node is ExtensionDeclaration) {
      name = node.name?.lexeme;
      kind = 'type';
    }
    if (node is GenericTypeAlias) {
      name = node.name.lexeme;
      kind = 'type';
    }
    if (node is FunctionDeclaration) {
      name = node.name.lexeme;
      kind = node.isGetter
          ? 'getter'
          : node.isSetter
          ? 'setter'
          : 'function';
    }
    if (node is MethodDeclaration) {
      name = node.name.lexeme;
      kind = node.isGetter
          ? 'getter'
          : node.isSetter
          ? 'setter'
          : 'function';
    }
    if (node is VariableDeclaration) {
      name = node.name.lexeme;
      kind = functions > 0 ? 'local' : 'field';
    }
    if (node is EnumConstantDeclaration) {
      name = node.name.lexeme;
      kind = 'field';
    }
    if (node is FormalParameter) {
      name = node.name?.lexeme;
      kind = 'parameter';
    }
    final push =
        name != null && ['type', 'function', 'getter', 'setter'].contains(kind);
    if (name != null && kind != null) {
      rows.add({
        'name': name,
        'qualified': [...scopes, name].join('.'),
        'kind': kind,
      });
    }
    if (push) {
      scopes.add(kind == 'getter' || kind == 'setter' ? '$name<$kind>' : name);
      if (kind != 'type') functions++;
    }
    // These scopes have no stable syntax-only identity; refuse their history.
    if (node is ConstructorDeclaration ||
        node is PrimaryConstructorDeclaration ||
        (node is FunctionExpression && node.parent is! FunctionDeclaration))
      return;
    super.visitNode(node);
    if (push) {
      scopes.removeLast();
      if (kind != 'type') functions--;
    }
  }
}

void main(List<String> args) {
  final input =
      jsonDecode(File(args.single).readAsStringSync()) as Map<String, dynamic>;
  final output = <String, dynamic>{};
  for (final entry in input.entries) {
    final parsed = parseString(
      content: entry.value as String,
      throwIfDiagnostics: false,
    );
    if (parsed.errors.isNotEmpty) {
      output[entry.key] = [];
      continue;
    }
    final names = Names();
    parsed.unit.accept(names);
    output[entry.key] = names.rows;
  }
  stdout.write(jsonEncode(output));
}
