// Parse feed declarations as syntax data; never import or evaluate source code.
import path from 'node:path';
import fs from 'node:fs';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const [entry,mode]=process.argv.slice(2);
const {packageRoot}=await import(pathToFileURL(path.resolve(path.dirname(entry),'../lib/adapters.mjs')).href);
const {parse}=createRequire(path.join(packageRoot(),'package.json'))('acorn');
const source=fs.readFileSync(0,'utf8'),tree=parse(source,{ecmaVersion:'latest',sourceType:'module'});
const wanted=new Set(['detectApi','PARSERS','WORKDAY_PAGE','WORKDAY_MAX_PAGES','workdaySearchTerms']);
const result={};
const visit=(node,work)=>{if(!node||typeof node!=='object')return;work(node);for(const value of Object.values(node)){if(Array.isArray(value))for(const item of value)visit(item,work);else if(value&&typeof value==='object')visit(value,work);}};
if(mode==='imports'){
  const imports=[],dynamic=[];
  visit(tree,node=>{
    if(['ImportDeclaration','ExportNamedDeclaration','ExportAllDeclaration'].includes(node.type)&&node.source)imports.push(node.source.value);
    if(node.type==='ImportExpression')dynamic.push(node.start);
  });
  process.stdout.write(JSON.stringify({imports,dynamic}));
}else if(mode==='commands'){
  const constants=new Map();
  for(const statement of tree.body)if(statement.type==='VariableDeclaration'&&statement.kind==='const'){
    for(const declaration of statement.declarations)if(declaration.id.type==='Identifier'&&declaration.init?.type==='Literal')constants.set(declaration.id.name,declaration.init.value);
  }
  const literal=node=>node?.type==='Literal'?node.value:node?.type==='Identifier'?constants.get(node.name):undefined;
  const properties=(object,command)=>{
    for(const property of object.properties){
      if(property.type==='SpreadElement'){
        if(property.argument.type==='ObjectExpression')properties(property.argument,command);
        else {for(const key of Object.keys(command))delete command[key];command.aliases=null;}
        continue;
      }
      if(property.computed){for(const key of Object.keys(command))delete command[key];command.aliases=null;continue;}
      const key=property.key?.name||property.key?.value;
      if(key==='aliases'){
        const value=property.value;
        command.aliases=value?.type==='ArrayExpression'&&value.elements.every(item=>item?.type==='Literal'&&typeof item.value==='string')?
          value.elements.map(item=>item.value):null;
        continue;
      }
      if(['site','name','domain','browser','access','description'].includes(key)&&property.type==='Property'&&!property.computed){
        const value=literal(property.value);
        if(value!==undefined)command[key]=value;else delete command[key];
      }
    }
  };
  const commands=[];
  visit(tree,node=>{
    if(node.type!=='CallExpression'||node.callee.type!=='Identifier'||node.callee.name!=='cli'||node.arguments[0]?.type!=='ObjectExpression')return;
    const command={};
    properties(node.arguments[0],command);
    commands.push(command);
  });
  process.stdout.write(JSON.stringify(commands));
}else{
for(const node of tree.body){
  if(node.type==='FunctionDeclaration'&&wanted.has(node.id?.name))result[node.id.name]=source.slice(node.start,node.end);
  if(node.type==='FunctionDeclaration'&&node.id?.name==='detectApi'){
    result.slug_patterns=[];
    visit(node,part=>{if(part.regex)result.slug_patterns.push(part.regex);});
  }
  if(node.type==='VariableDeclaration')for(const declaration of node.declarations){
    if(wanted.has(declaration.id?.name))result[declaration.id.name]=source.slice(declaration.init.start,declaration.init.end);
    if(declaration.id?.name==='PARSERS'&&declaration.init.type==='ObjectExpression')result.parser_names=declaration.init.properties.map(property=>property.key.name||property.key.value);
  }
  if(node.type==='FunctionDeclaration'&&node.id.name==='fetchWorkday'){
    result.workday_source=source.slice(node.start,node.end);
    visit(node,part=>{
      if(part.type==='VariableDeclarator'&&part.id.name==='api')result.workday_url=source.slice(part.init.start,part.init.end);
      if(part.type==='ForOfStatement'&&part.right.type==='Identifier'&&part.right.name==='posts'){
        const statements=part.body.body,at=statements.findIndex(statement=>statement.type==='ExpressionStatement'&&statement.expression.type==='CallExpression'&&statement.expression.callee.type==='MemberExpression'&&statement.expression.callee.object.name==='jobs'&&statement.expression.callee.property.name==='push');
        if(at>=0)result.workday_parser='(j, context)=>{const {host,site}=context;'+statements.slice(0,at).map(statement=>source.slice(statement.start,statement.end)).join('\n')+'\nreturn '+source.slice(statements[at].expression.arguments[0].start,statements[at].expression.arguments[0].end)+';}';
      }
    });
  }
}
if(!result.detectApi||!result.PARSERS)throw Error('The source scanner has no recognized feed schema declarations');
process.stdout.write(JSON.stringify(result));
}
