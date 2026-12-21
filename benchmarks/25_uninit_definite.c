// x 在任何路径上都没有赋值，读到的一定是未初始化值。
int main() {
  int x;
  return x;         //@ expect: bug
}
