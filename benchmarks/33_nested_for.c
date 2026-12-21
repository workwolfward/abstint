// 嵌套 for：内层下标 j 独立于外层，安全。
int main() {
  int a[4];
  int i;
  int j;
  for (i = 0; i < 4; i++) {
    for (j = 0; j < 4; j++) {
      a[j] = i + j;   //@ expect: safe
    }
  }
  return 0;
}
