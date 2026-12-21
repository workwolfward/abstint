// 循环条件 i <= 4 允许 i = 4，a[4] 越界（数组长度 4）。
int main() {
  int a[4];
  int i;
  i = 0;
  while (i <= 4) {
    a[i] = 0;        //@ expect: bug
    i = i + 1;
  }
  return 0;
}
